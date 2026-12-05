"""7x24 Autonomous Loop, Public Shadow Morning Brief & Realtime Monitor Hub (V7.0).

Unlocks full zero-admin-lockwall daily utility on Vercel Serverless + PostgreSQL:
1. `run_autopilot_cron_tick`:
   - Unified idempotent trigger invoked by:
     a) Vercel Cron (`0 0 * * *` -> 08:00 BJT morning brief + autopilot)
     b) GitHub Actions `quant_worker.yml` multi-session remote wakeups (US / CN / HK / Sat)
     c) Browser silent auto-catchup (`mode="if_stale"`, `<5ms` fast return when fresh)
   - Records durable `BackgroundJobRun` rows so `/api/settings/health` reflects live
     `background_scan` and `daily_report_scheduler` health without requiring a separate VPS daemon.
2. `build_public_shadow_daily_brief`:
   - Generates a plain-Chinese, actionable Morning/Evening Brief from the 50/30/20
     Autonomous Shadow Fleet + Shadow Arena Consensus + 6-Dim Quant Radar Top 3.
   - Zero private broker/account leakage; supports 1-click Resend delivery with daily idempotency.
   - Honest defensive stance: when no high-score setup exists, explicitly tells the user
     "今日无高胜率买点：管住手、多看少动".
3. `build_public_shadow_monitor_feed`:
   - Powers `/signals` Realtime Monitor without admin login walls by combining live Shadow
     `RISK_STOP` / `EXIT` / `ENTRY` events (`L1` / `L2`) with cross-market volume/gap anomalies (`L3`).
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

import database
from engine.autopilot import get_shadow_autopilot_status, run_shadow_autopilot_cycle
from engine.quant_analysis import scan_quant_analysis_radar
from engine.shadow_arena import (
    build_shadow_arena_report,
    list_arena_audit_events,
    run_arena_governance_cycle,
)
from models.monitor import BackgroundJobRun
from models.setting import AppSetting
from sentinel.email_providers import (
    OutgoingEmail,
    email_config_public,
    mask_email,
    resolve_alert_recipients,
    send_email,
)
from sentinel.delivery_status import normalize_delivery_status

logger = logging.getLogger(__name__)

BJT = ZoneInfo("Asia/Shanghai")
BRIEF_CACHE_KEY = "cloud.shadow_daily_brief_cache_v70"
BRIEF_PUBLIC_CACHE_KEY = f"{BRIEF_CACHE_KEY}:public"
BRIEF_SENT_DATE_KEY = "cloud.shadow_daily_brief_sent_date_v70"


def _utc_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _now_bjt() -> datetime:
    return datetime.now(timezone.utc).astimezone(BJT)


def _brief_cache_key(public_only: bool) -> str:
    """Keep anonymous/public briefs physically separate from owner-only cached reports."""
    return BRIEF_PUBLIC_CACHE_KEY if public_only else BRIEF_CACHE_KEY


def _record_job_run(
    *,
    job_name: str,
    business_key: str,
    status: str,
    duration_ms: float,
    scanned_count: int = 0,
    events_created: int = 0,
    notifications_sent: int = 0,
    errors_count: int = 0,
    summary: Optional[Dict[str, Any]] = None,
    error_detail: Optional[str] = None,
) -> None:
    """Persist a durable `BackgroundJobRun` record so `/api/settings/health` stays accurate."""
    try:
        from services.realtime_monitor import ensure_durable_job_run_schema

        ensure_durable_job_run_schema()
        now = _utc_naive()
        db = database.SessionLocal()
        try:
            row = BackgroundJobRun(
                job_name=job_name,
                business_key=business_key[:128],
                status=status,
                stage="COMPLETED" if status in ("OK", "DEGRADED") else "FAILED",
                lease_owner="serverless-autopilot-v70",
                heartbeat_at=now,
                started_at=now,
                finished_at=now,
                duration_ms=round(float(duration_ms), 2),
                scanned_count=int(scanned_count),
                events_created=int(events_created),
                notifications_sent=int(notifications_sent),
                errors_count=int(errors_count),
                summary_json=json.dumps(summary or {}, ensure_ascii=False),
                error_detail=(str(error_detail)[:480] if error_detail else None),
            )
            db.add(row)
            db.commit()
        finally:
            db.close()
    except Exception as exc:
        logger.debug("BackgroundJobRun write skipped for %s: %s", job_name, exc)


def build_public_shadow_daily_brief(
    *,
    force_refresh: bool = False,
    send_email_now: bool = False,
    force_email: bool = False,
    override_to: Any = None,
    bars_by_symbol_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Build (or serve fresh cached) plain-Chinese Shadow Morning/Evening Action Brief."""
    t0 = time.perf_counter()
    now_bjt = _now_bjt()
    date_bjt = now_bjt.strftime("%Y-%m-%d")
    time_bjt = now_bjt.strftime("%Y-%m-%d %H:%M BJT")
    cache_key = _brief_cache_key(public_only)

    # 1. Check 15-minute DB cache unless force_refresh or send_email_now or synthetic override
    if not force_refresh and not send_email_now and bars_by_symbol_override is None:
        try:
            db = database.SessionLocal()
            try:
                c_row = db.query(AppSetting).filter_by(key=cache_key).first()
                if c_row and c_row.value_json:
                    cached = json.loads(c_row.value_json)
                    gen_iso = cached.get("generated_at")
                    if cached.get("date_bjt") == date_bjt and gen_iso:
                        age_s = (datetime.now(timezone.utc) - datetime.fromisoformat(gen_iso)).total_seconds()
                        if 0 <= age_s <= 900:
                            cached["cache_hit"] = True
                            return cached
            finally:
                db.close()
        except Exception:
            pass

    # 2. Gather live Shadow Fleet + Arena Consensus + Cross-Market Top 3 Quant Radar
    fleet = get_shadow_autopilot_status(ensure_fleet=False, public_only=public_only)
    arena = build_shadow_arena_report(ensure_fleet=False, public_only=public_only)
    consensus = arena.get("consensus_picks") or []

    radar_res = scan_quant_analysis_radar(
        universe_ref="pool:US",
        max_symbols=8,
        period="1y",
        bars_by_symbol_override=bars_by_symbol_override,
        public_only=public_only,
    )
    radar_items = radar_res.get("items") or []
    strong_picks = [
        it
        for it in radar_items
        if float(it.get("composite_score") or 0.0) >= 62.0 and it.get("action_verdict") in ("STRONG_FOCUS", "PULLBACK_WATCH")
    ][:3]

    recent_sigs = fleet.get("recent_signals") or []
    risk_exits = [
        s for s in recent_sigs if str(s.get("action") or "").upper() in ("RISK_STOP", "EXIT", "REDUCE")
    ][:5]

    # Determine market stance honestly
    if len(consensus) > 0 or len(strong_picks) > 0:
        stance = "ACTIONABLE_FOCUS"
        stance_label_zh = f"今日精选关注（发现 {len(consensus)} 只多策略共振 · {len(strong_picks)} 只高分量化机会）"
        action_guide_zh = "优先看多套健康影子策略共同持仓/买入的共振标的，严格按回踩带观察并守好 ATR 止损红线，不追高。"
    else:
        stance = "DEFENSIVE_WAIT"
        stance_label_zh = "今日空仓/半仓防守观望（无高胜率共振买点）"
        action_guide_zh = "当前跨市场未出现高分多头共振买点，最赚钱的动作就是管住手、多看少动，保留现金耐心等企稳信号。"

    tot_eq_usd = float(fleet.get("total_equity") or 0.0)
    tot_eq_cny = float(fleet.get("total_equity_cny") or tot_eq_usd * 7.2)
    tot_ret = float(fleet.get("total_return_pct") or 0.0)
    worst_dd = float(fleet.get("worst_drawdown_pct") or 0.0)
    run_cnt = int(fleet.get("running_count") or 0)
    fleet_cnt = int(fleet.get("fleet_count") or 0)
    trades_cnt = int(fleet.get("total_virtual_trades") or 0)

    # 3. Compose plain-Chinese Markdown brief
    md_lines: List[str] = [
        f"# QuantPilot 实战早晚报（{date_bjt}）",
        "",
        f"> **今日作战定调：{stance_label_zh}**",
        f"> {action_guide_zh}",
        "",
        "## 一、50/30/20 自动影子战队总账（零真金模拟实战）",
        f"- **运行战队**：`{run_cnt} / {fleet_cnt}` 套（美股科技 50% · 港/A股龙头 30% · 主流加密 20%）",
        f"- **虚拟总资产**：**${tot_eq_usd:,.0f}**（折合人民币约 **¥{tot_eq_cny:,.0f}**）",
        f"- **累计模拟收益率**：**{tot_ret:+.2f}%** ｜ **组合最深回撤**：**-{worst_dd:.1f}%** ｜ **累计成交**：`{trades_cnt}` 笔",
        "",
    ]

    md_lines.append("## 二、多策略共振焦点标的（Shadow Arena Consensus）")
    if consensus:
        for idx, c in enumerate(consensus[:5], start=1):
            strats = "、".join(c.get("supporting_strategies_zh") or [])
            md_lines.append(
                f"{idx}. **{c['symbol']}**（{c.get('consensus_label_zh') or '多策略看多'}）— "
                f"共 `{c.get('supporting_count', 1)}` 套健康策略看多（{strats}），建议关注权重 `{c.get('avg_target_weight_pct', 0):.1f}%`。"
            )
    else:
        md_lines.append("- 当前暂无 ≥2 套健康策略同时看多的共振标的，维持分散或观望。")
    md_lines.append("")

    md_lines.append("## 三、今日六维量化高分机会 Top 3（次日开盘口径参考）")
    if strong_picks:
        for idx, p in enumerate(strong_picks, start=1):
            sigs_txt = " / ".join(p.get("active_signals_zh") or []) or p.get("action_verdict_label_zh") or "趋势稳健"
            md_lines.append(
                f"{idx}. **{p['symbol']}**（量化总分 **{p['composite_score']:.1f}** / 100 · {p.get('regime_label_zh')}）— "
                f"现价 `{p['last_close']}`，防守止损参考 `{p.get('stop_loss_price')}`，第一目标 `{p.get('target_1_price')}`（{sigs_txt}）。"
            )
    else:
        md_lines.append("- **今日无 ≥62 分的强势买点**：大盘或个股处于震荡分歧期，今天不勉强出手。")
    md_lines.append("")

    recent_arena_audits = list_arena_audit_events(
        limit=5,
        public_only=public_only,
    ).get("items") or []
    md_lines.append("## 四、近期风控止损与移动止盈提醒")
    if risk_exits:
        for r in risk_exits:
            md_lines.append(
                f"- **{r.get('symbol')}**（`{r.get('action')}` · {r.get('strategy_name_zh')}）：{r.get('reason_zh')}"
            )
    else:
        md_lines.append("- 当前持仓未触发 ATR 硬止损或回撤熔断红线，各影子盘风控状态正常。")
    md_lines.append("")
    md_lines.append("## 五、无人值守影子赛马守护动态（严格仅限虚拟盘）")
    if recent_arena_audits:
        for ev in recent_arena_audits[:4]:
            md_lines.append(
                f"- **[{ev.get('event_type_label_zh')}] {ev.get('strategy_name_zh')}**：{ev.get('reason_zh')}"
            )
    else:
        md_lines.append("- 全舰队运行平稳，近期未触发 3 日冷静期淘汰、分市场保底拦截或低相关自动补位。")
    md_lines.append("")
    md_lines.append("---")
    md_lines.append("*免责声明：本早晚报全部基于已闭合历史行情与自动影子虚拟盘（VIRTUAL_PAPER）生成，不触碰任何真实券商资金，亦不构成确定性收益承诺。*")

    markdown_text = "\n".join(md_lines)

    # 4. Compose clean mobile-friendly HTML for Resend delivery & in-page email preview
    picks_rows_html = ""
    if strong_picks:
        for p in strong_picks:
            picks_rows_html += (
                f"<tr>"
                f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;font-weight:700;'>{html.escape(str(p['symbol']))}</td>"
                f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;color:#059669;font-weight:700;'>{p['composite_score']:.1f} 分</td>"
                f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'>{p['last_close']}</td>"
                f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;color:#dc2626;'>{p.get('stop_loss_price')}</td>"
                f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;color:#0284c7;'>{p.get('target_1_price')}</td>"
                f"</tr>"
            )
    else:
        picks_rows_html = (
            "<tr><td colspan='5' style='padding:12px;color:#64748b;text-align:center;'>"
            "今日无高胜率买点 — 建议管住手、保留现金观望"
            "</td></tr>"
        )

    arena_audit_html = ""
    if recent_arena_audits:
        audit_li = "".join(
            f"<li style='margin:4px 0;'><strong>[{html.escape(str(ev.get('event_type_label_zh') or ''))}] "
            f"{html.escape(str(ev.get('strategy_name_zh') or ''))}</strong>：{html.escape(str(ev.get('reason_zh') or ''))}</li>"
            for ev in recent_arena_audits[:4]
        )
        arena_audit_html = (
            "<h3 style='font-size:15px;margin:16px 0 6px;'>无人值守影子赛马守护动态</h3>"
            f"<ul style='margin:0;padding-left:18px;font-size:12px;color:#334155;'>{audit_li}</ul>"
        )

    email_html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:640px;margin:0 auto;padding:20px;color:#0f172a;background:#ffffff;">
      <div style="background:#0f172a;color:#ffffff;padding:16px 20px;border-radius:12px;">
        <div style="font-size:12px;color:#94a3b8;">QuantPilot AI · 7×24 自动影子盘实战早报 · {html.escape(time_bjt)}</div>
        <h2 style="margin:6px 0 4px;font-size:18px;">{html.escape(stance_label_zh)}</h2>
        <div style="font-size:13px;color:#cbd5e1;">{html.escape(action_guide_zh)}</div>
      </div>
      <div style="margin:14px 0;padding:14px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;font-size:13px;">
        <strong>影子战队总资产：</strong>${tot_eq_usd:,.0f}（约 ¥{tot_eq_cny:,.0f}） ·
        <strong>累计收益：</strong><span style="color:{'#059669' if tot_ret >= 0 else '#dc2626'};font-weight:700;">{tot_ret:+.2f}%</span> ·
        <strong>运行中：</strong>{run_cnt}/{fleet_cnt} 套
      </div>
      <h3 style="font-size:15px;margin:16px 0 8px;">今日六维量化高分观察 Top 3</h3>
      <table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:13px;">
        <thead>
          <tr style="background:#f1f5f9;text-align:left;">
            <th style="padding:8px;">标的</th>
            <th style="padding:8px;">量化分</th>
            <th style="padding:8px;">参考现价</th>
            <th style="padding:8px;">ATR 止损位</th>
            <th style="padding:8px;">第一目标 T1</th>
          </tr>
        </thead>
        <tbody>{picks_rows_html}</tbody>
      </table>
      {arena_audit_html}
      <p style="margin-top:16px;font-size:11px;color:#64748b;">
        说明：本邮件由 QuantPilot 自动影子盘（VIRTUAL_PAPER）生成，零真实资金风险，历史胜率与参考价位不构成收益承诺。
      </p>
    </div>
    """.strip()

    email_delivery: Dict[str, Any] = {
        "attempted": False,
        "ok": False,
        "status": "NOT_REQUESTED",
        "message_plain_zh": "站内早晚报已生成。",
    }

    if send_email_now:
        recips = resolve_alert_recipients(override_to)
        if not recips:
            email_delivery = {
                "attempted": False,
                "ok": False,
                "status": "NOT_CONFIGURED",
                "message_plain_zh": "尚未配置收件邮箱，早报已在站内生成。",
            }
        else:
            # Daily idempotency guard for scheduled morning sends unless force_email=True
            already_sent_today = False
            if not force_email and not override_to:
                try:
                    db = database.SessionLocal()
                    try:
                        s_row = db.query(AppSetting).filter_by(key=BRIEF_SENT_DATE_KEY).first()
                        if s_row and s_row.value_json == date_bjt:
                            already_sent_today = True
                    finally:
                        db.close()
                except Exception:
                    pass

            if already_sent_today:
                email_delivery = {
                    "attempted": False,
                    "ok": True,
                    "status": "ALREADY_SENT_TODAY",
                    "recipients_masked": [mask_email(r) for r in recips],
                    "message_plain_zh": f"今日（{date_bjt}）实战早报邮件已获服务商受理，幂等锁已自动防重。",
                }
            else:
                idem_seed = f"qp-morning-brief:{date_bjt}:{','.join(recips)}:{'force' if force_email else 'sched'}"
                idem_key = "qp-brief-" + hashlib.sha256(idem_seed.encode("utf-8")).hexdigest()[:28]
                send_res = send_email(
                    OutgoingEmail(
                        subject=f"【QuantPilot 实战早报】{stance_label_zh} ({date_bjt})",
                        html=email_html,
                        text=markdown_text,
                        to=recips,
                        idempotency_key=idem_key,
                        tags={"module": "shadow_morning_brief", "date": date_bjt},
                    )
                )
                if send_res.ok:
                    try:
                        db = database.SessionLocal()
                        try:
                            s_row = db.query(AppSetting).filter_by(key=BRIEF_SENT_DATE_KEY).first()
                            if s_row is None:
                                db.add(AppSetting(key=BRIEF_SENT_DATE_KEY, value_json=date_bjt))
                            else:
                                s_row.value_json = date_bjt
                            db.commit()
                        finally:
                            db.close()
                    except Exception:
                        pass
                email_delivery = {
                    "attempted": True,
                    "ok": send_res.ok,
                    "status": send_res.status,
                    "provider": send_res.provider,
                    "message_id": send_res.message_id,
                    "recipients_masked": [mask_email(r) for r in recips],
                    "error": send_res.error,
                    "message_plain_zh": (
                        f"实战早报已获 {send_res.provider} 受理，目标 {', '.join(mask_email(r) for r in recips)}。"
                        if send_res.ok
                        else f"早报邮件发送未成功（{send_res.status}）：{send_res.error or '请检查 Resend 配置'}"
                    ),
                }

    payload: Dict[str, Any] = {
        "available": True,
        "cache_hit": False,
        "date_bjt": date_bjt,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stance": stance,
        "stance_label_zh": stance_label_zh,
        "action_guide_zh": action_guide_zh,
        "fleet_summary": {
            "running_count": run_cnt,
            "fleet_count": fleet_cnt,
            "total_equity_usd": round(tot_eq_usd, 2),
            "total_equity_cny": round(tot_eq_cny, 2),
            "total_return_pct": round(tot_ret, 2),
            "worst_drawdown_pct": round(worst_dd, 2),
            "total_virtual_trades": trades_cnt,
        },
        "consensus_picks": consensus[:5],
        "top_opportunities": strong_picks,
        "risk_exits": risk_exits,
        "markdown": markdown_text,
        "email_html": email_html,
        "email_delivery": email_delivery,
    }

    if bars_by_symbol_override is None:
        try:
            db = database.SessionLocal()
            try:
                c_row = db.query(AppSetting).filter_by(key=cache_key).first()
                raw_json = json.dumps(payload, ensure_ascii=False)
                if c_row is None:
                    db.add(AppSetting(key=cache_key, value_json=raw_json))
                else:
                    c_row.value_json = raw_json
                db.commit()
            finally:
                db.close()
        except Exception:
            pass

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    delivery_stage = str(email_delivery.get("status") or "").upper()
    delivery_failed = bool(send_email_now and not email_delivery.get("ok"))
    job_status = "DEGRADED" if delivery_failed else "OK"
    job_error = None
    if delivery_failed:
        job_error = (
            f"NOTIFICATION_{delivery_stage}"
            if delivery_stage in {"FAILED", "TIMEOUT", "NOT_CONFIGURED"}
            else "NOTIFICATION_DELIVERY_NOT_COMPLETED"
        )
    _record_job_run(
        job_name="daily_report",
        business_key=f"shadow_daily_brief:{date_bjt}",
        status=job_status,
        duration_ms=elapsed_ms,
        scanned_count=len(radar_items),
        events_created=len(strong_picks) + len(consensus),
        notifications_sent=1 if email_delivery.get("ok") and email_delivery.get("attempted") else 0,
        errors_count=1 if delivery_failed else 0,
        summary={
            "stance": stance,
            "date_bjt": date_bjt,
            "email_delivery_status": delivery_stage or "NOT_REQUESTED",
        },
        error_detail=job_error,
    )
    return payload


def build_public_shadow_monitor_feed(
    *,
    level: Optional[str] = None,
    include_market_anomalies: bool = True,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Build a zero-lockwall live monitor feed combining Shadow L1/L2 signals & Market L3 anomalies."""
    fleet = get_shadow_autopilot_status(ensure_fleet=False, public_only=public_only)
    sigs = fleet.get("recent_signals") or []

    items: List[Dict[str, Any]] = []
    counts = {"L1": 0, "L2": 0, "L3": 0}

    for s in sigs:
        act = str(s.get("action") or "").upper()
        if act in ("RISK_STOP", "EXIT"):
            lvl = "L1"
            dir_code = "RISK" if act == "RISK_STOP" else "EXIT"
            title_zh = f"{s.get('symbol')} 触发{'风控止损' if act == 'RISK_STOP' else '清仓锁利'}（{s.get('strategy_name_zh')}）"
        elif act == "REDUCE":
            lvl = "L2"
            dir_code = "EXIT"
            title_zh = f"{s.get('symbol')} 逢高减仓信号（{s.get('strategy_name_zh')}）"
        else:
            lvl = "L2"
            dir_code = "LONG"
            title_zh = f"{s.get('symbol')} {'新开仓买入' if act == 'ENTRY' else '顺势加仓'}（{s.get('strategy_name_zh')}）"

        counts[lvl] += 1
        items.append(
            {
                "event_id": s.get("signal_uid") or f"sig_{s.get('id')}",
                "symbol": s.get("symbol"),
                "market": s.get("market") or "US",
                "level": lvl,
                "direction": dir_code,
                "category_zh": "自动影子盘实战信号",
                "strategy_name_zh": s.get("strategy_name_zh"),
                "title_zh": title_zh,
                "trigger_price": s.get("reference_price"),
                "stop_loss": s.get("invalidation_price"),
                "target_weight_pct": s.get("target_weight_pct"),
                "reason_zh": s.get("reason_zh") or s.get("why_triggered_zh") or "",
                "delivery_status": normalize_delivery_status(
                    s.get("delivery_status")
                ),
                "bar_date": s.get("bar_date"),
                "is_formal_signal": s.get("classification") == "FORMAL",
            }
        )

    if include_market_anomalies:
        try:
            from intelligence.anomaly_radar import scan_anomaly_radar

            anom = scan_anomaly_radar(only_notable=True, limit=8)
            for a in anom.get("items") or []:
                counts["L3"] += 1
                items.append(
                    {
                        "event_id": a.get("event_id") or f"anom_{a.get('symbol')}",
                        "symbol": a.get("symbol"),
                        "market": "US",
                        "level": "L3",
                        "direction": "WATCH",
                        "category_zh": "量价异动观察（非买卖指令）",
                        "strategy_name_zh": "跨市场放量跳空雷达",
                        "title_zh": a.get("title_zh") or f"{a.get('symbol')} 量价异动观察",
                        "trigger_price": a.get("close"),
                        "stop_loss": None,
                        "target_weight_pct": None,
                        "reason_zh": a.get("plain_summary_zh") or "",
                        "delivery_status": "OBSERVATION_ONLY",
                        "bar_date": str(a.get("published_at_utc") or "")[:10],
                        "is_formal_signal": False,
                    }
                )
        except Exception as exc:
            logger.debug("Public monitor anomaly enrichment skipped: %s", exc)

    lvl_norm = str(level or "ALL").strip().upper()
    if lvl_norm in ("L1", "L2", "L3"):
        filtered = [it for it in items if it["level"] == lvl_norm]
    else:
        filtered = items

    email_meta = email_config_public()
    email_channel: Dict[str, Any] = {
        "configured": bool(email_meta.get("configured")),
    }
    if not public_only:
        email_channel.update(
            {
                "provider": email_meta.get("provider"),
                "priority_label_zh": email_meta.get("priority_label_zh"),
                "recipients_masked": email_meta.get("default_recipients_masked") or [],
            }
        )
    return {
        "available": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "active_counts": counts,
        "total_count": len(filtered),
        "email_channel": email_channel,
        "headline_plain_zh": (
            f"实时巡检共跟踪到 L1 风控离场 {counts['L1']} 条 · L2 影子调仓机会 {counts['L2']} 条 · L3 量价异动观察 {counts['L3']} 条。"
        ),
        "items": filtered[:40],
    }


def run_autopilot_cron_tick(
    *,
    mode: str = "autopilot",
    dispatch_email: bool = True,
    max_age_minutes: int = 360,
    bars_by_symbol_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Unified 7x24 serverless cron & browser-visit auto-catchup tick."""
    t0 = time.perf_counter()
    norm_mode = str(mode or "autopilot").strip().lower()

    # Fast path for browser auto-catchup (`if_stale`): <5ms DB check, zero external API calls when fresh!
    if norm_mode == "if_stale" and bars_by_symbol_override is None:
        cur_status = get_shadow_autopilot_status(ensure_fleet=True)
        last_eval_iso = cur_status.get("last_evaluated_at")
        if last_eval_iso:
            try:
                last_dt = datetime.fromisoformat(last_eval_iso)
                age_min = (datetime.now(timezone.utc) - last_dt).total_seconds() / 60.0
                if age_min < max(5, int(max_age_minutes or 360)):
                    return {
                        "ok": True,
                        "mode": norm_mode,
                        "skipped_fresh": True,
                        "age_minutes": round(age_min, 1),
                        "summary_plain_zh": f"自动影子盘距上次推演仅 {age_min:.0f} 分钟，无需重复补跑。",
                        "status": cur_status,
                    }
            except Exception:
                pass

    cycle_res = run_shadow_autopilot_cycle(
        lookback_bars=15,
        dispatch_email=dispatch_email,
        bars_by_symbol_override=bars_by_symbol_override,
        include_legacy_shadow=(bars_by_symbol_override is None),
    )

    governance_res: Optional[Dict[str, Any]] = None
    try:
        governance_res = run_arena_governance_cycle(
            trigger_source=f"autopilot_cron:{norm_mode}",
            dry_run=False,
            ensure_fleet=False,
        )
    except Exception as exc:
        logger.debug("Arena governance cycle skipped during cron tick: %s", exc)

    brief_res: Optional[Dict[str, Any]] = None
    if norm_mode in ("morning_brief", "both"):
        brief_res = build_public_shadow_daily_brief(
            force_refresh=True,
            send_email_now=dispatch_email,
            force_email=False,
            bars_by_symbol_override=bars_by_symbol_override,
        )

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    now_slot = _now_bjt().strftime("%Y-%m-%dT%H:%M")
    sent_cnt = 1 if (cycle_res.get("email_delivery") or {}).get("ok") else 0
    if brief_res and (brief_res.get("email_delivery") or {}).get("ok") and (brief_res.get("email_delivery") or {}).get("attempted"):
        sent_cnt += 1

    _record_job_run(
        job_name="monitor_cycle",
        business_key=f"autopilot_tick:{now_slot}",
        status="OK" if cycle_res.get("ok") else "DEGRADED",
        duration_ms=elapsed_ms,
        scanned_count=int(cycle_res.get("deployments_scanned") or 0),
        events_created=int(cycle_res.get("total_new_signals") or 0),
        notifications_sent=sent_cnt,
        errors_count=len(cycle_res.get("errors") or []),
        summary={
            "mode": norm_mode,
            "coverage_status": "OK" if cycle_res.get("ok") else "DEGRADED",
            "coverage_summary_zh": cycle_res.get("summary_plain_zh"),
            "arena_eliminated": int((governance_res or {}).get("eliminated_count") or 0),
            "arena_promoted": int((governance_res or {}).get("promoted_count") or 0),
        },
    )

    return {
        "ok": bool(cycle_res.get("ok")),
        "mode": norm_mode,
        "skipped_fresh": False,
        "autopilot": cycle_res,
        "arena_governance": governance_res,
        "morning_brief": brief_res,
        "summary_plain_zh": (
            f"{cycle_res.get('summary_plain_zh')} "
            + (str((brief_res.get("email_delivery") or {}).get("message_plain_zh") or "") if brief_res else "")
        ).strip(),
        "status": cycle_res.get("status"),
    }
