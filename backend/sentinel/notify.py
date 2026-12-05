"""Unified multi-channel notification outbox & ledger (v4.0).

Consolidates Email (Resend / SMTP), PushPlus (WeChat), Telegram Bot, Bark (iOS),
Discord, and saved Webhook (Feishu / DingTalk / Bark / Telegram / Generic JSON)
behind a single commit-before-send outbox table (`notification_deliveries`).

Guarantees:
- Outbox row is committed BEFORE any external HTTP/SMTP call (no duplicate push on commit error).
- Accurate category prefix per event type (fixes legacy hardcoded '趋势异动' mislabel).
- Measures and persists confirm->handoff and confirm->sent latency (SLA target <= 60s).
- Provider acceptance is distinct from delivery; no current path writes legacy ``SENT``.
- Never marks unconfigured or failed deliveries as accepted; sanitizes all secrets from errors.
"""

from __future__ import annotations

import html
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.exc import IntegrityError

from config import settings
from database import SessionLocal, ensure_monitor_tables
from models.monitor import NotificationDelivery, SignalEvent
from sentinel.delivery_status import (
    DELIVERED,
    FAILED,
    NOT_CONFIGURED,
    PROVIDER_ACCEPTED,
    is_accepted_delivery,
    normalize_delivery_status,
)
from sentinel.email_providers import (
    OutgoingEmail,
    classify_delivery_stage,
    default_recipients,
    email_config_public,
    mask_email,
    sanitize_provider_error,
    send_email,
)
from sentinel.provider_responses import (
    ProviderAcceptance,
    validate_bark,
    validate_discord,
    validate_pushplus,
    validate_saved_webhook,
    validate_telegram,
)

logger = logging.getLogger(__name__)

BJT = ZoneInfo("Asia/Shanghai")
SUPPORTED_UNIFIED_CHANNELS = ("email", "pushplus", "telegram", "bark", "discord", "webhook")
STALE_PENDING_SECONDS = 600

CATEGORY_PREFIX_ZH: Dict[str, str] = {
    "SIGNAL_L1": "【QuantPilot L1 风险退出】",
    "SIGNAL_L2": "【QuantPilot L2 交易机会】",
    "HOLDING_RISK": "【QuantPilot L1 持仓风险】",
    "PRICE_ALERT": "【QuantPilot 价格/均线提醒】",
    "TREND_ALERT": "【QuantPilot 缠论结构信号】",
    "VOLUME_VOLATILITY": "【QuantPilot 量价波动异动】",
    "NEWS_CATALYST": "【QuantPilot 重大事件提醒】",
    "INVALIDATED": "【QuantPilot 信号失效通知】",
    "KILL_SWITCH": "【QuantPilot L1 紧急熔断】",
    "PENDING_CONFIRM": "【QuantPilot 待人工确认委托】",
    "SYSTEM_HEALTH": "【QuantPilot L1 系统监控告警】",
    "TEST": "【QuantPilot 通知连通性测试】",
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_naive(dt: Optional[datetime] = None) -> datetime:
    d = dt or _utc_now()
    if d.tzinfo is not None:
        return d.astimezone(timezone.utc).replace(tzinfo=None)
    return d


def _fmt_bjt(dt: Optional[datetime]) -> str:
    if dt is None:
        return _utc_now().astimezone(BJT).strftime("%Y-%m-%d %H:%M:%S BJT")
    d = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return d.astimezone(BJT).strftime("%Y-%m-%d %H:%M:%S BJT")


def _ccy_sym(currency: str) -> str:
    return {"CNY": "¥", "HKD": "HK$", "USD": "$", "USDT": "$", "USDC": "$"}.get(
        str(currency or "USD").upper(), "$"
    )


def _fmt_price(val: Optional[float], currency: str = "USD") -> str:
    if val is None:
        return "—"
    s = _ccy_sym(currency)
    return f"{s}{val:,.2f}" if abs(val) >= 1 else f"{s}{val:.4f}"


def _sanitize_error(raw: Any) -> str:
    text = sanitize_provider_error(raw)
    for sec in (
        settings.PUSHPLUS_TOKEN,
        settings.DISCORD_WEBHOOK_URL,
        settings.TELEGRAM_BOT_TOKEN,
        settings.BARK_DEVICE_KEY,
    ):
        s = (sec or "").strip()
        if s and len(s) >= 6:
            text = text.replace(s, "[REDACTED]")
    return text[:480]


def _load_saved_webhook() -> Dict[str, Any]:
    try:
        from trend.monitor import _load_webhook_row

        return _load_webhook_row() or {}
    except Exception:
        return {}


def unified_channels_status() -> Dict[str, Dict[str, Any]]:
    """Return non-secret status for every supported outbound notification channel."""
    email_meta = email_config_public()
    recips = default_recipients()
    try:
        from services.report_delivery import get_report_settings

        saved_r = get_report_settings().get("recipients") or []
        if saved_r:
            recips = saved_r
    except Exception:
        pass

    wh = _load_saved_webhook()
    wh_configured = bool(wh.get("enabled") and str(wh.get("url") or "").strip())

    tg_configured = bool(
        (settings.TELEGRAM_BOT_TOKEN or "").strip() and (settings.TELEGRAM_CHAT_ID or "").strip()
    )
    bark_configured = bool((settings.BARK_DEVICE_KEY or "").strip())
    pushplus_configured = bool((settings.PUSHPLUS_TOKEN or "").strip())
    discord_configured = bool((settings.DISCORD_WEBHOOK_URL or "").strip())

    return {
        "email": {
            "configured": bool(email_meta["configured"] and recips),
            "provider": email_meta["provider"],
            "target_masked": ", ".join(mask_email(r) for r in recips) if recips else None,
        },
        "pushplus": {
            "configured": pushplus_configured,
            "provider": "pushplus",
            "target_masked": "PushPlus 微信" if pushplus_configured else None,
        },
        "telegram": {
            "configured": tg_configured,
            "provider": "telegram",
            "target_masked": f"chat:{str(settings.TELEGRAM_CHAT_ID)[:3]}***" if tg_configured else None,
        },
        "bark": {
            "configured": bark_configured,
            "provider": "bark",
            "target_masked": f"Bark iOS ({str(settings.BARK_DEVICE_KEY)[:3]}***)" if bark_configured else None,
        },
        "discord": {
            "configured": discord_configured,
            "provider": "discord",
            "target_masked": "Discord Webhook" if discord_configured else None,
        },
        "webhook": {
            "configured": wh_configured,
            "provider": str(wh.get("provider") or "webhook") if wh_configured else None,
            "target_masked": f"Webhook ({wh.get('provider')})" if wh_configured else None,
        },
    }


def build_category_prefix(event_category: str, level: str = "L2") -> str:
    cat = str(event_category or "").strip().upper()
    if cat in CATEGORY_PREFIX_ZH:
        return CATEGORY_PREFIX_ZH[cat]
    lvl = str(level or "").strip().upper()
    if lvl == "L1":
        return CATEGORY_PREFIX_ZH["SIGNAL_L1"]
    if lvl == "L2":
        return CATEGORY_PREFIX_ZH["SIGNAL_L2"]
    return "【QuantPilot 监控通知】"


def format_signal_event_payload(ev: Dict[str, Any]) -> Dict[str, str]:
    """Build complete formal alert text & mobile HTML containing every required field."""
    ccy = ev.get("currency") or "USD"
    sym = ev.get("symbol") or ""
    mkt = ev.get("market") or ""
    direction = ev.get("direction") or ""
    level = ev.get("level") or "L2"
    strategy = ev.get("strategy_name") or "量化规则"
    trigger_time = _fmt_bjt(ev.get("confirmed_ts"))
    price_str = _fmt_price(ev.get("trigger_price"), ccy)

    entry_range = (
        f"{_fmt_price(ev.get('entry_low'), ccy)} – {_fmt_price(ev.get('entry_high'), ccy)}"
        if ev.get("entry_low") and ev.get("entry_high")
        else price_str
    )
    sl_str = _fmt_price(ev.get("stop_loss"), ccy)
    tp1_str = _fmt_price(ev.get("target_1"), ccy)
    tp2_str = _fmt_price(ev.get("target_2"), ccy)
    rr_str = f"1:{ev['risk_reward_ratio']:.2f}" if ev.get("risk_reward_ratio") else "—"
    budget_str = f"{ev['risk_budget_pct']}%" if ev.get("risk_budget_pct") is not None else "≤1.5%"
    valid_str = str(ev.get("valid_until") or "当日收盘/次周期有效")
    inval_str = str(ev.get("invalidation_condition") or "价格反向跌破止损位或触发条件不再满足")

    delay_sec = ev.get("data_delay_seconds")
    delay_str = f"约 {int(delay_sec)} 秒" if isinstance(delay_sec, (int, float)) else "未披露"
    src_str = f"{ev.get('data_source') or '网关'}（质量：{ev.get('data_quality') or 'UNKNOWN'} · 延迟：{delay_str}）"

    hist = ev.get("historical_stats") or {}
    if isinstance(hist, str):
        try:
            hist = json.loads(hist)
        except Exception:
            hist = {}
    if hist.get("win_rate_pct") is not None:
        hist_str = (
            f"近 30–180 日胜率 {hist['win_rate_pct']}%（已结算 {hist.get('settled', 0)} 笔"
            + (f"，Brier {hist['brier_score']}" if hist.get("brier_score") is not None else "")
            + (f"，样本外 Sharpe {hist['oos_sharpe']}" if hist.get("oos_sharpe") is not None else "")
            + (f"，DSR {hist['dsr_pct']}%" if hist.get("dsr_pct") is not None else "")
            + "）"
        )
    elif hist.get("oos_sharpe") is not None:
        hist_str = (
            f"12阶样本外 Sharpe {hist['oos_sharpe']} · 样本外净收益 {hist.get('oos_return_pct', 0):+.2f}% · "
            f"DSR {hist.get('dsr_pct', '—')}% · PBO {round(float(hist['pbo']) * 100, 1) if hist.get('pbo') is not None else '—'}%"
        )
    elif hist.get("note"):
        hist_str = str(hist["note"])
    else:
        hist_str = "历史结算样本尚不足（新策略/观察期，请严格控制仓位）"

    sig_tier = str(ev.get("signal_tier") or "").upper()
    tier_label = (
        "正式已验真策略信号（可按授权执行）"
        if sig_tier == "FORMAL"
        else ("风控防守保护信号" if sig_tier == "PROTECTIVE_RISK" else "研究候选观察信号（未经12阶实盘准入，禁自动实盘）")
    )
    risk_note = str(ev.get("risk_note") or "量化信号仅供参考，实盘前须核对盘口流动性与事件黑窗。")
    detail_url = str(ev.get("detail_url") or "")

    lines = [
        f"标的：{sym}（市场：{mkt} · 方向：{direction} · 级别：{level} · 性质：{tier_label}）",
        f"触发时间：{trigger_time} | 触发价格：{price_str} | 策略：{strategy}",
        f"触发依据：{ev.get('trigger_basis') or '满足注册策略条件'}",
        f"入场条件与参考区间：{entry_range}",
        f"止损：{sl_str} | 止盈目标1：{tp1_str} | 目标2：{tp2_str} | 预计盈亏比：{rr_str}",
        f"建议风险预算：{budget_str} | 信号有效期：{valid_str}",
        f"策略失效条件：{inval_str}",
        f"数据来源与延迟：{src_str}",
        f"历史策略表现：{hist_str}",
        f"当前风险说明：{risk_note}",
    ]
    if detail_url:
        lines.append(f"查看详情：{detail_url}")
    text_body = "\n".join(lines)

    # Mobile-friendly Glacier inline-CSS HTML alert card
    accent = "#DC2626" if level == "L1" else "#0284C7"
    badge_bg = "#FEF2F2" if level == "L1" else "#EFF6FF"
    e = lambda v: html.escape(str(v or ""))
    rows = [
        ("标的 / 市场 / 方向", f"{sym} · {mkt} · {direction}"),
        ("触发时间与价格", f"{trigger_time} · {price_str}"),
        ("策略名称", strategy),
        ("信号触发依据", ev.get("trigger_basis") or "—"),
        ("入场参考区间", entry_range),
        ("止损 / 止盈 / 盈亏比", f"止损 {sl_str} · 目标1 {tp1_str} · 目标2 {tp2_str} · 盈亏比 {rr_str}"),
        ("建议风险预算与有效期", f"单笔 {budget_str} · 有效期 {valid_str}"),
        ("策略失效条件", inval_str),
        ("数据来源与延迟", src_str),
        ("历史策略表现", hist_str),
        ("当前风险说明", risk_note),
    ]
    tr_html = "".join(
        f'<tr><td style="padding:7px 8px;border-bottom:1px solid #F1F5F9;color:#64748B;font-size:12px;font-weight:600;width:34%;vertical-align:top;">{e(k)}</td>'
        f'<td style="padding:7px 8px;border-bottom:1px solid #F1F5F9;color:#0F172A;font-size:13px;line-height:1.55;">{e(v)}</td></tr>'
        for k, v in rows
    )
    cta = (
        f'<div style="margin-top:14px;text-align:center;"><a href="{e(detail_url)}" '
        f'style="display:inline-block;padding:9px 18px;background:{accent};color:#FFFFFF;border-radius:8px;text-decoration:none;font-size:13px;font-weight:600;">查看标的与信号详情</a></div>'
        if detail_url
        else ""
    )
    html_body = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"/>'
        '<meta name="viewport" content="width=device-width,initial-scale=1.0"/></head>'
        '<body style="margin:0;padding:16px 10px;background:#F4F7FB;font-family:-apple-system,BlinkMacSystemFont,\'PingFang SC\',sans-serif;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;margin:0 auto;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;">'
        f'<tr><td style="padding:16px 18px;border-bottom:1px solid #E2E8F0;background:{badge_bg};border-radius:12px 12px 0 0;">'
        f'<div style="font-size:11px;font-weight:700;color:{accent};letter-spacing:0.06em;">QUANTPILOT AI · {e(level)} 即时监控提醒</div>'
        f'<div style="font-size:17px;font-weight:700;color:#0F172A;margin-top:4px;">{e(ev.get("title") or sym)}</div>'
        "</td></tr>"
        f'<tr><td style="padding:12px 16px;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">{tr_html}</table>{cta}'
        '<div style="margin-top:12px;font-size:11px;color:#64748B;">本通知由 QuantPilot AI 独立监控进程自动触发，非自动实盘下单指令，请结合风控预算人工确认。</div>'
        "</td></tr></table></body></html>"
    )
    return {"text": text_body, "html": html_body}


def _provider_send_result(
    provider: str,
    acceptance: ProviderAcceptance,
    latency_ms: float,
) -> Dict[str, Any]:
    return {
        "ok": acceptance.ok,
        "status": acceptance.status,
        "provider": provider,
        "message_id": acceptance.message_id,
        "error": _sanitize_error(acceptance.error) if acceptance.error else None,
        "latency_ms": latency_ms,
        "delivery_stage": PROVIDER_ACCEPTED if acceptance.ok else FAILED,
    }


def _not_configured_result(provider: str, error: str) -> Dict[str, Any]:
    return {
        "ok": False,
        "status": NOT_CONFIGURED,
        "provider": provider,
        "message_id": None,
        "error": error,
        "latency_ms": None,
        "delivery_stage": NOT_CONFIGURED,
    }


def _send_telegram(title: str, body: str, timeout: float = 10.0) -> Dict[str, Any]:
    token = (settings.TELEGRAM_BOT_TOKEN or "").strip()
    chat_id = (settings.TELEGRAM_CHAT_ID or "").strip()
    if not token or not chat_id:
        return _not_configured_result(
            "telegram",
            "未配置 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID",
        )
    t0 = time.perf_counter()
    try:
        resp = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": f"{title}\n\n{body}"[:4000], "disable_web_page_preview": True},
            timeout=timeout,
        )
        lat = round((time.perf_counter() - t0) * 1000.0, 1)
        return _provider_send_result("telegram", validate_telegram(resp), lat)
    except Exception as exc:
        return {
            "ok": False,
            "status": FAILED,
            "provider": "telegram",
            "message_id": None,
            "error": _sanitize_error(f"{type(exc).__name__}: {exc}"),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "delivery_stage": FAILED,
        }


def _send_bark(title: str, body: str, *, level: str = "L2", url: str = "", timeout: float = 10.0) -> Dict[str, Any]:
    key = (settings.BARK_DEVICE_KEY or "").strip()
    if not key:
        return _not_configured_result("bark", "未配置 BARK_DEVICE_KEY")
    server = (settings.BARK_SERVER_URL or "https://api.day.app").strip().rstrip("/")
    payload: Dict[str, Any] = {
        "device_key": key,
        "title": title[:120],
        "body": body[:2000],
        "group": "QuantPilot",
        "level": "timeSensitive" if level == "L1" else "active",
    }
    if url:
        payload["url"] = url
    t0 = time.perf_counter()
    try:
        resp = httpx.post(f"{server}/push", json=payload, timeout=timeout)
        lat = round((time.perf_counter() - t0) * 1000.0, 1)
        return _provider_send_result("bark", validate_bark(resp), lat)
    except Exception as exc:
        return {
            "ok": False,
            "status": FAILED,
            "provider": "bark",
            "message_id": None,
            "error": _sanitize_error(f"{type(exc).__name__}: {exc}"),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "delivery_stage": FAILED,
        }


def _send_pushplus(title: str, body: str, timeout: float = 10.0) -> Dict[str, Any]:
    token = (settings.PUSHPLUS_TOKEN or "").strip()
    if not token:
        return _not_configured_result("pushplus", "未配置 PUSHPLUS_TOKEN")
    t0 = time.perf_counter()
    try:
        resp = httpx.post(
            "https://www.pushplus.plus/send",
            json={"token": token, "title": title[:120], "content": body, "template": "markdown"},
            timeout=timeout,
        )
        lat = round((time.perf_counter() - t0) * 1000.0, 1)
        return _provider_send_result("pushplus", validate_pushplus(resp), lat)
    except Exception as exc:
        return {
            "ok": False,
            "status": FAILED,
            "provider": "pushplus",
            "message_id": None,
            "error": _sanitize_error(f"{type(exc).__name__}: {exc}"),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "delivery_stage": FAILED,
        }


def _send_discord(title: str, body: str, timeout: float = 10.0) -> Dict[str, Any]:
    url = (settings.DISCORD_WEBHOOK_URL or "").strip()
    if not url:
        return _not_configured_result("discord", "未配置 DISCORD_WEBHOOK_URL")
    t0 = time.perf_counter()
    try:
        resp = httpx.post(url, json={"content": f"**{title}**\n{body}"[:1900]}, timeout=timeout)
        lat = round((time.perf_counter() - t0) * 1000.0, 1)
        return _provider_send_result("discord", validate_discord(resp), lat)
    except Exception as exc:
        return {
            "ok": False,
            "status": FAILED,
            "provider": "discord",
            "message_id": None,
            "error": _sanitize_error(f"{type(exc).__name__}: {exc}"),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "delivery_stage": FAILED,
        }


def _send_saved_webhook(
    title: str,
    body: str,
    *,
    symbol: str,
    event_category: str,
    level: str,
    detail_url: str = "",
    timeout: float = 8.0,
) -> Dict[str, Any]:
    saved = _load_saved_webhook()
    url = str(saved.get("url") or "").strip()
    provider = str(saved.get("provider") or "feishu").strip().lower()
    if not saved.get("enabled") or not url:
        return _not_configured_result(provider, "未启用站内自定义 Webhook")
    full_text = f"{title}\n{body}"
    if provider == "feishu":
        payload: Dict[str, Any] = {"msg_type": "text", "content": {"text": full_text}}
    elif provider == "dingtalk":
        payload = {"msgtype": "text", "text": {"content": full_text}}
    elif provider == "bark":
        payload = {"title": title[:120], "body": body[:2000], "group": "QuantPilot", **({"url": detail_url} if detail_url else {})}
    elif provider == "telegram":
        payload = {"chat_id": str(saved.get("telegram_chat_id") or "").strip(), "text": full_text[:4000]}
    else:
        payload = {
            "event": f"quantpilot.{event_category.lower()}",
            "level": level,
            "symbol": symbol,
            "title": title,
            "body": body,
            "detail_url": detail_url or None,
            "timestamp": _utc_now().isoformat(),
        }
    t0 = time.perf_counter()
    try:
        resp = httpx.post(url, json=payload, timeout=timeout)
        lat = round((time.perf_counter() - t0) * 1000.0, 1)
        return _provider_send_result(
            provider,
            validate_saved_webhook(provider, resp),
            lat,
        )
    except Exception as exc:
        return {
            "ok": False,
            "status": FAILED,
            "provider": provider,
            "message_id": None,
            "error": _sanitize_error(f"{type(exc).__name__}: {exc}"),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "delivery_stage": FAILED,
        }


def _is_stale_pending(row: NotificationDelivery) -> bool:
    ref = row.updated_at or row.created_at
    if ref is None:
        return True
    return (_utc_naive() - ref).total_seconds() >= STALE_PENDING_SECONDS


def serialize_notification_delivery(row: NotificationDelivery) -> Dict[str, Any]:
    stale_p = row.status == "PENDING" and _is_stale_pending(row)
    stage_meta = classify_delivery_stage(
        row.status,
        row.error_detail,
        is_stale_pending=stale_p,
        provider_message_id=row.provider_message_id,
    )
    return {
        "id": row.id,
        "event_id": row.event_id,
        "event_category": row.event_category,
        "level": row.level,
        "symbol": row.symbol,
        "title": row.title,
        "dedupe_key": row.dedupe_key,
        "channel": row.channel,
        "provider": row.provider,
        "target_masked": row.target_masked,
        "status": normalize_delivery_status(
            row.status,
            provider_message_id=row.provider_message_id,
        ),
        "delivery_stage": stage_meta["delivery_stage"],
        "delivery_stage_label_zh": stage_meta["delivery_stage_label_zh"],
        "is_stale_pending": stale_p,
        "attempts": row.attempts,
        "provider_message_id": row.provider_message_id,
        "error_detail": row.error_detail,
        "confirmed_ts": row.confirmed_ts.isoformat() if row.confirmed_ts else None,
        "handed_ts": row.handed_ts.isoformat() if row.handed_ts else None,
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
        "latency_ms": row.latency_ms,
        "confirm_to_handoff_ms": row.confirm_to_handoff_ms,
        "confirm_to_sent_ms": row.confirm_to_sent_ms,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def dispatch_unified_notification(
    *,
    event_category: str,
    level: str,
    symbol: str,
    title: str,
    text_body: str,
    html_body: Optional[str] = None,
    event_id: Optional[int] = None,
    dedupe_base: Optional[str] = None,
    channels: Optional[Sequence[str]] = None,
    confirmed_ts: Optional[datetime] = None,
    detail_url: str = "",
    record_unconfigured: bool = False,
) -> Dict[str, Any]:
    """Commit-before-send unified dispatcher writing all channel deliveries to `notification_deliveries`."""
    ensure_monitor_tables()
    cat = str(event_category or "SIGNAL_L2").strip().upper()
    lvl = str(level or "L2").strip().upper()
    sym = str(symbol or "SYSTEM").strip().upper()
    prefix = build_category_prefix(cat, lvl)
    prefixed_title = title if title.startswith("【") else f"{prefix}{title}"

    raw_channels = (
        list(channels)
        if channels is not None
        else [c.strip().lower() for c in (settings.MONITOR_NOTIFY_CHANNELS or "email,pushplus,telegram,bark,discord,webhook").split(",") if c.strip()]
    )
    target_channels = [c for c in dict.fromkeys(raw_channels) if c in SUPPORTED_UNIFIED_CHANNELS] or ["email"]
    ch_status = unified_channels_status()

    conf_naive = _utc_naive(confirmed_ts) if confirmed_ts is not None else _utc_naive()
    results: List[Dict[str, Any]] = []
    first_handoff: Optional[datetime] = None
    first_sent: Optional[datetime] = None

    for ch in target_channels:
        meta = ch_status.get(ch) or {}
        configured = bool(meta.get("configured"))
        if not configured and not record_unconfigured:
            results.append(
                {
                    "channel": ch,
                    "status": NOT_CONFIGURED,
                    "deduped": False,
                    "delivery": None,
                }
            )
            continue

        dedupe_key = f"{dedupe_base}:{ch}" if dedupe_base else None
        handed_now = _utc_naive()
        c2h_ms = max(0.0, round((handed_now - conf_naive).total_seconds() * 1000.0, 1))

        # PHASE 1: Outbox claim & COMMIT before external send!
        db = SessionLocal()
        row_id: Optional[int] = None
        try:
            if dedupe_key:
                existing = db.query(NotificationDelivery).filter_by(dedupe_key=dedupe_key).first()
                if existing is not None:
                    if is_accepted_delivery(
                        existing.status,
                        provider_message_id=existing.provider_message_id,
                    ) or (existing.status == "PENDING" and not _is_stale_pending(existing)):
                        results.append(
                            {
                                "channel": ch,
                                "status": "DEDUPED",
                                "deduped": True,
                                "delivery": serialize_notification_delivery(existing),
                            }
                        )
                        continue
                    existing.status = "PENDING"
                    existing.title = prefixed_title[:255]
                    existing.error_detail = None
                    existing.handed_ts = handed_now
                    existing.confirm_to_handoff_ms = c2h_ms
                    db.commit()
                    row_id = existing.id
            if row_id is None:
                row = NotificationDelivery(
                    event_id=event_id,
                    event_category=cat,
                    level=lvl,
                    symbol=sym,
                    title=prefixed_title[:255],
                    dedupe_key=dedupe_key,
                    channel=ch,
                    provider=meta.get("provider"),
                    target_masked=meta.get("target_masked"),
                    status="PENDING" if configured else NOT_CONFIGURED,
                    attempts=0,
                    error_detail=None if configured else f"未配置 {ch} 通道凭据",
                    confirmed_ts=conf_naive,
                    handed_ts=handed_now,
                    confirm_to_handoff_ms=c2h_ms,
                )
                db.add(row)
                try:
                    db.commit()
                    db.refresh(row)
                    row_id = row.id
                except IntegrityError:
                    db.rollback()
                    ex = db.query(NotificationDelivery).filter_by(dedupe_key=dedupe_key).first()
                    results.append(
                        {
                            "channel": ch,
                            "status": "DEDUPED",
                            "deduped": True,
                            "delivery": serialize_notification_delivery(ex) if ex else None,
                        }
                    )
                    continue
                if not configured:
                    results.append(
                        {
                            "channel": ch,
                            "status": NOT_CONFIGURED,
                            "deduped": False,
                            "delivery": serialize_notification_delivery(row),
                        }
                    )
                    continue
        finally:
            db.close()

        if first_handoff is None:
            first_handoff = handed_now

        # PHASE 2: Execute real outbound HTTP/SMTP call outside any open DB transaction
        if ch == "email":
            recips = default_recipients()
            try:
                from services.report_delivery import get_report_settings

                saved_r = get_report_settings().get("recipients") or []
                if saved_r:
                    recips = saved_r
            except Exception:
                pass
            html_out = html_body or (
                f'<div style="font-family:sans-serif;max-width:600px;margin:0 auto;padding:16px;">'
                f'<h3>{html.escape(prefixed_title)}</h3>'
                f'<pre style="white-space:pre-wrap;font-family:inherit;line-height:1.6;">{html.escape(text_body)}</pre></div>'
            )
            e_res = send_email(
                OutgoingEmail(
                    subject=prefixed_title[:200],
                    html=html_out,
                    text=text_body,
                    to=recips,
                    idempotency_key=f"qp-ntf-{row_id}" if row_id else None,
                )
            )
            send_out = e_res.to_dict()
        elif ch == "pushplus":
            send_out = _send_pushplus(prefixed_title, text_body)
        elif ch == "telegram":
            send_out = _send_telegram(prefixed_title, text_body)
        elif ch == "bark":
            send_out = _send_bark(prefixed_title, text_body, level=lvl, url=detail_url)
        elif ch == "discord":
            send_out = _send_discord(prefixed_title, text_body)
        else:
            send_out = _send_saved_webhook(
                prefixed_title,
                text_body,
                symbol=sym,
                event_category=cat,
                level=lvl,
                detail_url=detail_url,
            )

        # PHASE 3: Persist final outcome & latency
        sent_now = _utc_naive()
        c2s_ms = max(0.0, round((sent_now - conf_naive).total_seconds() * 1000.0, 1)) if send_out.get("ok") else None
        db = SessionLocal()
        try:
            row = db.query(NotificationDelivery).filter_by(id=row_id).first()
            if row is not None:
                row.provider = send_out.get("provider") or row.provider
                row.attempts = int(row.attempts or 0) + 1
                row.latency_ms = send_out.get("latency_ms")
                send_status = normalize_delivery_status(
                    send_out.get("status"),
                    provider_message_id=send_out.get("message_id"),
                )
                if send_out.get("ok") and is_accepted_delivery(
                    send_status,
                    provider_message_id=send_out.get("message_id"),
                ):
                    row.status = send_status
                    row.provider_message_id = send_out.get("message_id") or None
                    row.error_detail = None
                    row.sent_at = sent_now
                    row.confirm_to_sent_ms = c2s_ms
                    if first_sent is None:
                        first_sent = sent_now
                else:
                    row.status = send_status if send_status in (FAILED, NOT_CONFIGURED) else FAILED
                    row.provider_message_id = None
                    row.error_detail = send_out.get("error")
                db.commit()
                db.refresh(row)
                results.append(
                    {
                        "channel": ch,
                        "status": row.status,
                        "deduped": False,
                        "delivery": serialize_notification_delivery(row),
                    }
                )
        finally:
            db.close()

    # Back-populate SignalEvent latency metrics if linked
    if event_id is not None and (first_handoff is not None or first_sent is not None):
        db = SessionLocal()
        try:
            ev_row = db.query(SignalEvent).filter_by(id=event_id).first()
            if ev_row is not None:
                if first_handoff and ev_row.handed_to_notifier_ts is None:
                    ev_row.handed_to_notifier_ts = first_handoff
                    if ev_row.confirmed_ts:
                        ev_row.confirm_to_handoff_ms = max(
                            0.0, round((first_handoff - ev_row.confirmed_ts).total_seconds() * 1000.0, 1)
                        )
                if first_sent and ev_row.notified_ts is None:
                    ev_row.notified_ts = first_sent
                    if ev_row.state in ("DETECTED", "CONFIRMED"):
                        ev_row.state = "NOTIFIED"
                    if ev_row.confirmed_ts:
                        ev_row.confirm_to_sent_ms = max(
                            0.0, round((first_sent - ev_row.confirmed_ts).total_seconds() * 1000.0, 1)
                        )
                    if ev_row.market_event_ts:
                        ev_row.event_to_sent_ms = max(
                            0.0, round((first_sent - ev_row.market_event_ts).total_seconds() * 1000.0, 1)
                        )
                db.commit()
        finally:
            db.close()

    provider_accepted_count = sum(
        1 for row in results if row.get("status") == PROVIDER_ACCEPTED
    )
    delivered_count = sum(
        1 for row in results if row.get("status") == DELIVERED
    )
    return {
        "event_id": event_id,
        "event_category": cat,
        "level": lvl,
        "symbol": sym,
        # Historical compatibility: sent_count means provider-accepted/delivered.
        "sent_count": provider_accepted_count + delivered_count,
        "provider_accepted_count": provider_accepted_count,
        "delivered_count": delivered_count,
        "deduped_count": sum(1 for r in results if r["status"] == "DEDUPED"),
        "failed_count": sum(1 for r in results if r["status"] == FAILED),
        "unconfigured_count": sum(
            1
            for r in results
            if r["status"] in (NOT_CONFIGURED, "SKIPPED_UNCONFIGURED")
        ),
        "results": results,
    }


def list_notification_deliveries(
    *,
    limit: int = 50,
    channel: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    ensure_monitor_tables()
    db = SessionLocal()
    try:
        q = db.query(NotificationDelivery)
        if channel:
            q = q.filter(NotificationDelivery.channel == channel.strip().lower())
        if status:
            q = q.filter(NotificationDelivery.status == status.strip().upper())
        if category:
            q = q.filter(NotificationDelivery.event_category == category.strip().upper())
        total = q.count()
        rows = q.order_by(NotificationDelivery.id.desc()).limit(max(1, min(int(limit or 50), 200))).all()
        return {"total": total, "items": [serialize_notification_delivery(r) for r in rows]}
    finally:
        db.close()
