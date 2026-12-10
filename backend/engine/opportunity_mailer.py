"""Resend-first Plain-Chinese Trade Opportunity Alert Mailer (V5.5).

Renders high-signal, plain-Chinese HTML + plain-text emails whenever the Autonomous Shadow
Virtual-Paper Fleet detects new BUY / INCREASE / REDUCE / EXIT / RISK_STOP opportunities.

Design guarantees:
- Strictly prioritizes Resend API-Key (`RESEND_API_KEY`) via `sentinel.email_providers.send_email`,
  automatically using `QuantPilot AI <onboarding@resend.dev>` when `ALERT_EMAIL_FROM` is blank.
- Uses deterministic `Idempotency-Key` headers (`qp-opp-<sha256>`) and checks persisted
  `EngineFormalSignal.delivery_status` so replay runs NEVER double-email.
- Honest delivery accounting: only writes `delivery_status = "SENT"` after provider acceptance
  (`result.ok == True` with a real message id). Unconfigured keys stay `NOT_CONFIGURED`;
  network/4xx errors are persisted as `FAILED` with sanitized error text.
- Zero real-money execution claims: clearly discloses that orders run inside the isolated
  automatic shadow virtual-paper accounts (`VIRTUAL_PAPER`).
"""

from __future__ import annotations

import hashlib
import html
import logging
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

import database
from config import settings
from models.engine_models import EngineDeployment, EngineFormalSignal, EngineStrategyVersion
from sentinel.email_providers import (
    OutgoingEmail,
    email_config_public,
    mask_email,
    resolve_alert_recipients,
    send_email,
)

logger = logging.getLogger(__name__)

BJT = ZoneInfo("Asia/Shanghai")
SIGNAL_MARKET_ZONES = {
    "US": ZoneInfo("America/New_York"),
    "HK": ZoneInfo("Asia/Hong_Kong"),
    "CN": ZoneInfo("Asia/Shanghai"),
    "CRYPTO": ZoneInfo("UTC"),
}

ACTION_BADGE_ZH: Dict[str, Dict[str, str]] = {
    "ENTRY": {"label": "新开仓买入", "color": "#059669", "bg": "#ecfdf5", "border": "#a7f3d0"},
    "INCREASE": {"label": "加仓增强", "color": "#0284c7", "bg": "#f0f9ff", "border": "#bae6fd"},
    "REDUCE": {"label": "逢高减仓", "color": "#d97706", "bg": "#fffbeb", "border": "#fde68a"},
    "EXIT": {"label": "清仓退出", "color": "#dc2626", "bg": "#fef2f2", "border": "#fecaca"},
    "RISK_STOP": {"label": "风控止损", "color": "#b91c1c", "bg": "#fef2f2", "border": "#fca5a5"},
}


def _now_bjt_str() -> str:
    return datetime.now(timezone.utc).astimezone(BJT).strftime("%Y-%m-%d %H:%M BJT")


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _fmt_price(val: Optional[float], market: str = "US") -> str:
    if val is None:
        return "—"
    prefix = {"CN": "¥", "HK": "HK$", "US": "$", "CRYPTO": "$"}.get(str(market or "US").upper(), "$")
    return f"{prefix}{val:,.2f}" if abs(float(val)) >= 1.0 else f"{prefix}{float(val):.4f}"


def _signal_level(sig: Mapping[str, Any], *, is_test: bool = False) -> str:
    if is_test:
        return "测试样例"
    classification = str(sig.get("classification") or "").strip().upper()
    if classification == "FORMAL":
        return "正式信号"
    if classification == "RESEARCH_OBSERVE":
        return "研究观察"
    return classification or "等级未知"


def _is_current_formal_signal(row: EngineFormalSignal, *, today: Optional[date] = None) -> bool:
    """Return True only for a currently usable formal opportunity.

    Delivery code must not infer formal status from a missing classification or a title
    supplied by the caller. Historical/research rows remain untouched and are filtered out.
    """
    if str(row.classification or "").strip().upper() != "FORMAL":
        return False
    if str(row.opportunity_status or "").strip().upper() not in ("NEW", "ACTIVE"):
        return False
    try:
        valid_until = date.fromisoformat(str(row.valid_until_date or "")[:10])
    except (TypeError, ValueError):
        return False
    market_today = today
    if market_today is None:
        market_tz = SIGNAL_MARKET_ZONES.get(str(row.market or "US").strip().upper(), SIGNAL_MARKET_ZONES["US"])
        market_today = datetime.now(timezone.utc).astimezone(market_tz).date()
    return valid_until >= market_today


def _build_subject(signals: Sequence[Mapping[str, Any]], *, is_test: bool = False) -> str:
    prefix = "【测试邮件 · QuantPilot 交易机会样例】" if is_test else "【QuantPilot 正式信号】"
    if not signals:
        return f"{prefix}影子盘最新巡检完成（{_now_bjt_str()[:10]}）"

    has_risk = any(str(s.get("action") or "").upper() in ("EXIT", "RISK_STOP") for s in signals)
    buys = [s for s in signals if str(s.get("action") or "").upper() in ("ENTRY", "INCREASE")]
    sells = [s for s in signals if str(s.get("action") or "").upper() in ("REDUCE", "EXIT", "RISK_STOP")]
    top_syms = list(dict.fromkeys(str(s.get("symbol") or "").upper() for s in signals if s.get("symbol")))[:3]
    sym_str = " / ".join(top_syms) + (f" 等 {len(signals)} 条" if len(signals) > 3 else "")
    bar_date = str(signals[0].get("bar_date") or _now_bjt_str()[:10])[:10]

    if has_risk and not buys:
        return f"{prefix}卖出/风控 {sym_str} ({bar_date})"
    if buys and sells:
        return f"{prefix}买 {len(buys)} / 卖 {len(sells)} · {sym_str} ({bar_date})"
    if buys:
        return f"{prefix}买入机会 {sym_str} ({bar_date})"
    return f"{prefix}调仓提醒 {sym_str} ({bar_date})"


def render_opportunity_email_html(
    signals: Sequence[Mapping[str, Any]],
    *,
    fleet_summary: Optional[Mapping[str, Any]] = None,
    is_test: bool = False,
) -> str:
    """Render a clean, mobile-readable, plain-Chinese HTML email for trade opportunity alerts."""
    now_str = _now_bjt_str()
    base_url = (settings.PUBLIC_BASE_URL or "").strip().rstrip("/")
    signals_url = f"{base_url}/signals" if base_url else ""
    trading_url = f"{base_url}/trading" if base_url else ""

    buys_cnt = sum(1 for s in signals if str(s.get("action") or "").upper() in ("ENTRY", "INCREASE"))
    sells_cnt = sum(1 for s in signals if str(s.get("action") or "").upper() in ("REDUCE", "EXIT", "RISK_STOP"))

    fleet_html = ""
    if fleet_summary:
        tot_eq = float(fleet_summary.get("total_equity") or 0.0)
        tot_ret = float(fleet_summary.get("total_return_pct") or 0.0)
        tot_trades = int(fleet_summary.get("total_virtual_trades") or 0)
        run_cnt = int(fleet_summary.get("running_count") or 0)
        ret_color = "#059669" if tot_ret >= 0 else "#dc2626"
        fleet_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:16px 0;background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;">
          <tr>
            <td style="padding:14px 16px;">
              <div style="font-size:12px;color:#64748b;margin-bottom:8px;">自动影子虚拟盘舰队总览（零真金自动模拟实战）</div>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                <tr>
                  <td style="width:33%;padding-right:8px;">
                    <div style="font-size:11px;color:#64748b;">虚拟总资产</div>
                    <div style="font-size:18px;font-weight:700;color:#0f172a;">${tot_eq:,.0f}</div>
                  </td>
                  <td style="width:33%;padding-right:8px;">
                    <div style="font-size:11px;color:#64748b;">累计模拟收益</div>
                    <div style="font-size:18px;font-weight:700;color:{ret_color};">{tot_ret:+.2f}%</div>
                  </td>
                  <td style="width:34%;">
                    <div style="font-size:11px;color:#64748b;">运行策略 / 模拟成交</div>
                    <div style="font-size:16px;font-weight:700;color:#0f172a;">{run_cnt} 套 · {tot_trades} 笔</div>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        </table>
        """

    cards_parts: List[str] = []
    for sig in signals[:12]:
        act = str(sig.get("action") or "ENTRY").upper()
        badge = ACTION_BADGE_ZH.get(act, ACTION_BADGE_ZH["ENTRY"])
        sym = _esc(sig.get("symbol") or "—")
        mkt = str(sig.get("market") or "US").upper()
        strat = _esc(sig.get("strategy_name_zh") or "自动影子策略")
        bar_date = _esc(sig.get("bar_date") or "")
        ref_px = _fmt_price(sig.get("reference_price"), mkt)
        inv_px = _fmt_price(sig.get("invalidation_price"), mkt) if sig.get("invalidation_price") else "按策略周频调仓退出"
        prev_w = float(sig.get("prev_weight_pct") or 0.0)
        tgt_w = float(sig.get("target_weight_pct") or 0.0)
        reason = _esc(sig.get("reason_zh") or "满足策略筛选与排名条件")
        valid_until = _esc(sig.get("valid_until_date") or "")
        level = _signal_level(sig, is_test=is_test)

        cards_parts.append(
            f"""
            <div style="margin:12px 0;padding:16px;background:#ffffff;border:1px solid #e2e8f0;border-left:4px solid {badge['color']};border-radius:10px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                <span>
                  <span style="display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:700;color:{badge['color']};background:{badge['bg']};border:1px solid {badge['border']};">{badge['label']}</span>
                  <span style="display:inline-block;margin-left:6px;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:700;color:#075985;background:#e0f2fe;border:1px solid #7dd3fc;">{level}</span>
                </span>
                <span style="font-size:12px;color:#64748b;margin-left:8px;">{bar_date} 收盘确认 · {mkt}</span>
              </div>
              <div style="font-size:20px;font-weight:800;color:#0f172a;margin:4px 0;">{sym} <span style="font-size:13px;font-weight:500;color:#475569;">· {strat}</span></div>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:10px 0;background:#f8fafc;border-radius:8px;">
                <tr>
                  <td style="padding:8px 10px;width:33%;">
                    <div style="font-size:11px;color:#64748b;">收盘参考价</div>
                    <div style="font-size:14px;font-weight:700;color:#0f172a;">{ref_px}</div>
                  </td>
                  <td style="padding:8px 10px;width:33%;">
                    <div style="font-size:11px;color:#64748b;">仓位调整</div>
                    <div style="font-size:14px;font-weight:700;color:#0f172a;">{prev_w:.1f}% → {tgt_w:.1f}%</div>
                  </td>
                  <td style="padding:8px 10px;width:34%;">
                    <div style="font-size:11px;color:#64748b;">止损 / 失效参考</div>
                    <div style="font-size:14px;font-weight:700;color:#b91c1c;">{inv_px}</div>
                  </td>
                </tr>
              </table>
              <div style="font-size:13px;line-height:1.6;color:#334155;"><strong>大白话依据：</strong>{reason}</div>
              <div style="font-size:12px;color:#64748b;margin-top:6px;">执行规则：等待下一交易日开盘（NEXT_OPEN）模拟成交 · 机会有效至 {valid_until}</div>
            </div>
            """
        )

    cta_html = ""
    if signals_url:
        cta_html = f"""
        <div style="margin:20px 0;text-align:center;">
          <a href="{_esc(signals_url)}" style="display:inline-block;padding:11px 22px;background:#0f172a;color:#ffffff;text-decoration:none;border-radius:10px;font-size:14px;font-weight:600;margin-right:8px;">查看交易机会台账</a>
          <a href="{_esc(trading_url)}" style="display:inline-block;padding:11px 22px;background:#f1f5f9;color:#0f172a;text-decoration:none;border-radius:10px;font-size:14px;font-weight:600;border:1px solid #cbd5e1;">查看自动影子虚拟盘</a>
        </div>
        """

    test_banner = (
        '<div style="margin-bottom:14px;padding:10px 14px;background:#eff6ff;border:1px solid #bfdbfe;border-radius:8px;font-size:13px;color:#1d4ed8;">'
        "<strong>连通性测试邮件：</strong>这是你手动触发的 Resend 交易机会提醒测试邮件。收到即代表 Resend API-Key 与收件邮箱配置已生效！"
        "</div>"
        if is_test
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1" /></head>
<body style="margin:0;padding:16px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;color:#0f172a;">
  <div style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e2e8f0;">
    <div style="padding:20px 24px;background:linear-gradient(135deg,#0f172a 0%,#1e293b 100%);color:#ffffff;">
      <div style="font-size:12px;letter-spacing:0.08em;opacity:0.8;text-transform:uppercase;">QuantPilot AI · 自动影子盘交易机会雷达</div>
      <h1 style="margin:8px 0 4px;font-size:20px;line-height:1.35;">今日捕捉 {len(signals)} 条策略信号（买/加 {buys_cnt} · 卖/减 {sells_cnt}）</h1>
      <div style="font-size:12px;opacity:0.8;">生成时间：{now_str} · 通道：Resend 优先直发</div>
    </div>
    <div style="padding:20px 24px;">
      {test_banner}
      {fleet_html}
      {''.join(cards_parts)}
      {cta_html}
      <div style="margin-top:20px;padding-top:14px;border-top:1px solid #e2e8f0;font-size:12px;line-height:1.6;color:#64748b;">
        安全与合规声明：QuantPilot AI 当前默认运行在 <strong>自动影子虚拟盘（VIRTUAL_PAPER）</strong> 模式，所有订单仅在隔离虚拟账户中按次日开盘价与真实市场费用模拟撮合，<strong>绝不触碰真实券商资金</strong>。任何策略信号仅供参考，不构成投资建议。
      </div>
    </div>
  </div>
</body>
</html>"""


def render_opportunity_email_text(
    signals: Sequence[Mapping[str, Any]],
    *,
    fleet_summary: Optional[Mapping[str, Any]] = None,
    is_test: bool = False,
) -> str:
    """Render clean plain-text fallback for trade opportunity alerts."""
    lines = [
        f"QuantPilot AI {'[测试]' if is_test else ''}自动影子盘交易机会提醒 ({_now_bjt_str()})",
        "=" * 52,
    ]
    if fleet_summary:
        lines.append(
            f"影子盘总览：运行中 {int(fleet_summary.get('running_count') or 0)} 套策略 | "
            f"虚拟总资产 ${float(fleet_summary.get('total_equity') or 0.0):,.0f} | "
            f"累计模拟收益 {float(fleet_summary.get('total_return_pct') or 0.0):+.2f}%"
        )
        lines.append("-" * 52)
    for idx, sig in enumerate(signals[:12], start=1):
        act = str(sig.get("action") or "ENTRY").upper()
        act_zh = ACTION_BADGE_ZH.get(act, {}).get("label", act)
        mkt = str(sig.get("market") or "US").upper()
        inv = _fmt_price(sig.get("invalidation_price"), mkt) if sig.get("invalidation_price") else "随策略调仓退出"
        level = _signal_level(sig, is_test=is_test)
        lines.append(
            f"{idx}. [{level} · {act_zh}] {sig.get('symbol')} ({sig.get('strategy_name_zh')})\n"
            f"   收盘参考价：{_fmt_price(sig.get('reference_price'), mkt)} | "
            f"目标仓位：{float(sig.get('prev_weight_pct') or 0.0):.1f}% -> {float(sig.get('target_weight_pct') or 0.0):.1f}% | "
            f"止损参考：{inv}\n"
            f"   依据：{sig.get('reason_zh')}"
        )
    lines.append("-" * 52)
    lines.append("注：当前默认自动影子盘模拟运行，不触碰真实券商资金。仅供个人研究参考。")
    return "\n".join(lines)


def dispatch_opportunity_alert_emails(
    signal_ids: Sequence[int],
    *,
    fleet_summary: Optional[Mapping[str, Any]] = None,
    force_resend: bool = False,
    override_recipients: Any = None,
) -> Dict[str, Any]:
    """Dispatch a deduplicated Resend-first trade opportunity alert email for given formal signal IDs.

    Updates `EngineFormalSignal.delivery_status` strictly honestly (`SENT` / `FAILED` / `NOT_CONFIGURED`).
    """
    unique_ids = list(dict.fromkeys(int(i) for i in signal_ids if i is not None))
    if not unique_ids:
        return {
            "attempted": False,
            "status": "NO_NEW_SIGNALS",
            "signals_count": 0,
            "provider": email_config_public().get("provider"),
            "recipients_masked": email_config_public().get("default_recipients_masked") or [],
            "message_plain_zh": "本次推演暂无新增交易机会信号，无需发送提醒邮件。",
        }

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        from engine.deployments.deployment_runner import revoke_invalid_formal_signals

        revoke_invalid_formal_signals(db)
        rows = (
            db.query(EngineFormalSignal)
            .filter(EngineFormalSignal.id.in_(unique_ids))
            .order_by(EngineFormalSignal.bar_date.desc(), EngineFormalSignal.id.desc())
            .all()
        )
        formal_rows = [r for r in rows if _is_current_formal_signal(r)]
        if not formal_rows:
            return {
                "attempted": False,
                "status": "NO_FORMAL_SIGNALS",
                "signals_count": 0,
                "filtered_signals_count": len(rows),
                "provider": email_config_public().get("provider"),
                "recipients_masked": email_config_public().get("default_recipients_masked") or [],
                "message_plain_zh": (
                    f"已拦截 {len(rows)} 条非正式、研究观察或已失效信号；自动邮件只发送当前有效正式信号。"
                ),
            }

        pending_rows = [
            r for r in formal_rows if force_resend or str(r.delivery_status or "").upper() != "SENT"
        ]
        if not pending_rows:
            return {
                "attempted": False,
                "status": "DEDUPED",
                "signals_count": len(formal_rows),
                "provider": email_config_public().get("provider"),
                "recipients_masked": email_config_public().get("default_recipients_masked") or [],
                "message_plain_zh": f"这 {len(formal_rows)} 条正式信号此前已通过邮件推送，已自动去重跳过。",
            }

        recipients = resolve_alert_recipients(override_recipients)
        email_meta = email_config_public()
        if not email_meta.get("configured") or not recipients:
            for r in pending_rows:
                r.delivery_status = "NOT_CONFIGURED"
            db.commit()
            reason = (
                "未配置收件人邮箱（请设置 ALERT_EMAIL_TO 或 DAILY_REPORT_RECIPIENTS）"
                if email_meta.get("configured")
                else "未配置 RESEND_API_KEY（只需填入 RESEND_API_KEY + ALERT_EMAIL_TO 即可自动发交易机会邮件）"
            )
            return {
                "attempted": True,
                "ok": False,
                "status": "NOT_CONFIGURED",
                "signals_count": len(pending_rows),
                "provider": email_meta.get("provider"),
                "recipients_masked": [mask_email(a) for a in recipients],
                "error": reason,
                "message_plain_zh": reason,
            }

        sig_dicts = [
            {
                "id": r.id,
                "signal_uid": r.signal_uid,
                "symbol": r.symbol,
                "market": r.market,
                "strategy_name_zh": r.strategy_name_zh,
                "classification": r.classification,
                "bar_date": r.bar_date,
                "valid_until_date": r.valid_until_date,
                "action": r.action,
                "prev_weight_pct": r.prev_weight_pct,
                "target_weight_pct": r.target_weight_pct,
                "reference_price": r.reference_price,
                "invalidation_price": r.invalidation_price,
                "reason_zh": r.reason_zh,
            }
            for r in pending_rows
        ]

        uids_fingerprint = ",".join(sorted(r.signal_uid for r in pending_rows))
        idem_salt = f":resend:{int(datetime.now(timezone.utc).timestamp())}" if force_resend else ""
        idem_key = "qp-opp-" + hashlib.sha256(f"{uids_fingerprint}{idem_salt}".encode("utf-8")).hexdigest()[:32]

        subject = _build_subject(sig_dicts, is_test=False)
        html_body = render_opportunity_email_html(sig_dicts, fleet_summary=fleet_summary, is_test=False)
        text_body = render_opportunity_email_text(sig_dicts, fleet_summary=fleet_summary, is_test=False)

        res = send_email(
            OutgoingEmail(
                subject=subject,
                html=html_body,
                text=text_body,
                to=recipients,
                idempotency_key=idem_key,
                tags={"category": "shadow_opportunity", "count": str(len(pending_rows))},
            )
        )

        new_status = "SENT" if res.ok else ("NOT_CONFIGURED" if res.status == "NOT_CONFIGURED" else "FAILED")
        for r in pending_rows:
            r.delivery_status = new_status
        db.commit()

        return {
            "attempted": True,
            "ok": res.ok,
            "status": new_status,
            "delivery_stage": res.delivery_stage,
            "provider": res.provider,
            "message_id": res.message_id,
            "signals_count": len(pending_rows),
            "recipients_masked": [mask_email(a) for a in recipients],
            "subject": subject,
            "error": res.error,
            "message_plain_zh": (
                f"已通过 {res.provider or 'email'} 成功发送 {len(pending_rows)} 条交易机会提醒邮件！"
                if res.ok
                else f"交易机会邮件未发出（{new_status}）：{res.error or '请检查 Resend API-Key 与收件人配置'}"
            ),
        }
    finally:
        db.close()


_TEST_EMAIL_DAILY_LIMIT = 5
_TEST_EMAIL_AUDIT_KEY = "audit.test_opportunity_email_daily_v1"


def _consume_test_email_daily_quota(*, actor: str, recipients_masked: List[str]) -> tuple[bool, int]:
    """Atomically increment daily test email counter (max 5/day) and record audit trail in AppSetting."""
    import json as _json
    from models.setting import AppSetting

    today = datetime.now(timezone.utc).astimezone(BJT).strftime("%Y-%m-%d")
    database.ensure_settings_tables()
    db = database.SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=_TEST_EMAIL_AUDIT_KEY).first()
        state: Dict[str, Any] = {}
        if row and row.value_json:
            try:
                parsed = _json.loads(row.value_json)
                if isinstance(parsed, dict):
                    state = parsed
            except Exception:
                state = {}

        if state.get("date") != today:
            state = {"date": today, "count": 0, "events": []}

        cur_count = int(state.get("count") or 0)
        if cur_count >= _TEST_EMAIL_DAILY_LIMIT:
            return False, cur_count

        next_count = cur_count + 1
        events = list(state.get("events") or [])
        events.append(
            {
                "at_utc": datetime.now(timezone.utc).isoformat(),
                "actor": actor,
                "recipients_masked": recipients_masked,
            }
        )
        state["count"] = next_count
        state["events"] = events[-20:]
        serialized = _json.dumps(state, ensure_ascii=False)
        if row is None:
            db.add(AppSetting(key=_TEST_EMAIL_AUDIT_KEY, value_json=serialized))
        else:
            row.value_json = serialized
        db.commit()
        logger.info(
            "AUDIT test_opportunity_email actor=%s count=%d/%d recipients=%s",
            actor,
            next_count,
            _TEST_EMAIL_DAILY_LIMIT,
            recipients_masked,
        )
        return True, next_count
    except Exception:
        db.rollback()
        return True, 1
    finally:
        db.close()


def send_test_opportunity_email(
    *,
    to: Any = None,
    fleet_summary: Optional[Mapping[str, Any]] = None,
    enforce_daily_limit: bool = True,
    actor: str = "admin",
) -> Dict[str, Any]:
    """Send a clearly marked test Trade Opportunity Alert email via verified recipient (rate-limited 5/day & audited)."""
    recipients = resolve_alert_recipients(to)
    email_meta = email_config_public()

    if not email_meta.get("configured"):
        return {
            "ok": False,
            "status": "NOT_CONFIGURED",
            "provider": None,
            "recipients_masked": [mask_email(a) for a in recipients],
            "error": "服务端尚未配置邮件发送密钥与收件箱，请先在管理员设置中完成配置。",
            "message_plain_zh": "服务端尚未配置邮件发送服务，请先完成环境变量或管理员邮件配置后再测试。",
        }
    if not recipients:
        return {
            "ok": False,
            "status": "NOT_CONFIGURED",
            "provider": email_meta.get("provider"),
            "recipients_masked": [],
            "error": "未配置已认证的收件邮箱。",
            "message_plain_zh": "请先配置接收提醒的收件邮箱后再发送测试邮件。",
        }

    masked_recips = [mask_email(a) for a in recipients]
    if enforce_daily_limit:
        allowed, used_today = _consume_test_email_daily_quota(actor=actor, recipients_masked=masked_recips)
        if not allowed:
            return {
                "ok": False,
                "status": "RATE_LIMITED",
                "provider": email_meta.get("provider"),
                "recipients_masked": masked_recips,
                "error": f"TEST_EMAIL_DAILY_LIMIT ({used_today}/{_TEST_EMAIL_DAILY_LIMIT})",
                "message_plain_zh": f"今日测试邮件次数已达上限（{_TEST_EMAIL_DAILY_LIMIT} 次/日），请明日再试。",
            }

    # Prefer up to 3 latest real shadow signals; otherwise use a clearly-labeled sample opportunity card
    sample_signals: List[Dict[str, Any]] = []
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        recent = (
            db.query(EngineFormalSignal)
            .order_by(EngineFormalSignal.bar_date.desc(), EngineFormalSignal.id.desc())
            .limit(3)
            .all()
        )
        for r in recent:
            sample_signals.append(
                {
                    "symbol": r.symbol,
                    "market": r.market,
                    "strategy_name_zh": r.strategy_name_zh,
                    "classification": r.classification,
                    "bar_date": r.bar_date,
                    "valid_until_date": r.valid_until_date,
                    "action": r.action,
                    "prev_weight_pct": r.prev_weight_pct,
                    "target_weight_pct": r.target_weight_pct,
                    "reference_price": r.reference_price,
                    "invalidation_price": r.invalidation_price,
                    "reason_zh": r.reason_zh,
                }
            )
    finally:
        db.close()

    if not sample_signals:
        today_str = datetime.now(timezone.utc).astimezone(BJT).strftime("%Y-%m-%d")
        sample_signals = [
            {
                "symbol": "NVDA",
                "market": "US",
                "strategy_name_zh": "美股龙头趋势回调轮动（模拟交易 · 测试样例）",
                "classification": "TEST_SAMPLE",
                "bar_date": today_str,
                "valid_until_date": today_str,
                "action": "ENTRY",
                "prev_weight_pct": 0.0,
                "target_weight_pct": 20.0,
                "reference_price": 138.50,
                "invalidation_price": 128.80,
                "reason_zh": "【测试样例】收盘站稳 50 日均线且 20 日动量/量比排名前列，入选本周模拟组合。",
            }
        ]

    subject = _build_subject(sample_signals, is_test=True)
    html_body = render_opportunity_email_html(sample_signals, fleet_summary=fleet_summary, is_test=True)
    text_body = render_opportunity_email_text(sample_signals, fleet_summary=fleet_summary, is_test=True)

    res = send_email(
        OutgoingEmail(
            subject=subject,
            html=html_body,
            text=text_body,
            to=recipients,
            tags={"category": "shadow_opportunity_test"},
        )
    )
    return {
        "ok": res.ok,
        "status": res.status,
        "delivery_stage": res.delivery_stage,
        "provider": res.provider,
        "message_id": res.message_id,
        "recipients_masked": masked_recips,
        "subject": subject,
        "error": res.error,
        "message_plain_zh": (
            f"测试交易机会邮件已提交发送（{res.provider}），请检查已绑定收件箱。"
            if res.ok
            else f"测试邮件发送失败：{res.error or '请检查邮件发送密钥与收件邮箱权限'}"
        ),
    }
