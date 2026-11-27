"""Mobile-friendly HTML and plain-text email renderers for the daily research report.

Uses inline CSS only (QQ Mail / Gmail / Apple Mail compatible), single-column
640px layout, Glacier palette, and explicit provenance footnotes on every judgment.
"""

from __future__ import annotations

import html
from typing import Any, Dict, List, Optional


def _e(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _fmt_price(price: Optional[float], currency: str = "USD", is_index: bool = False) -> str:
    if price is None:
        return "不可用"
    if is_index:
        return f"{price:,.2f}"
    sym = {"CNY": "¥", "HKD": "HK$", "USD": "$", "USDT": "$", "USDC": "$"}.get(currency.upper(), "$")
    if abs(price) >= 1000:
        return f"{sym}{price:,.2f}"
    if abs(price) >= 1:
        return f"{sym}{price:.2f}"
    return f"{sym}{price:.4f}"


def _fmt_pct(pct: Optional[float]) -> str:
    if pct is None:
        return "—"
    return f"{pct:+.2f}%"


def _pct_color(pct: Optional[float]) -> str:
    if pct is None:
        return "#64748B"
    if pct > 0:
        return "#059669"
    if pct < 0:
        return "#DC2626"
    return "#475569"


def _provenance_html(prov: Optional[Dict[str, Any]]) -> str:
    if not prov:
        return ""
    rows = [
        ("来源", prov.get("source") or "未标注"),
        ("时间", prov.get("as_of") or "未标注"),
        ("依据", prov.get("basis") or "未标注"),
        ("风险", prov.get("risks") or "未标注"),
        ("失效条件", prov.get("invalidation") or "未标注"),
    ]
    parts = "".join(
        f'<div style="margin:2px 0;"><span style="color:#64748B;font-weight:600;">{_e(k)}：</span>'
        f'<span style="color:#334155;">{_e(v)}</span></div>'
        for k, v in rows
    )
    return (
        '<div style="margin-top:8px;padding:8px 10px;background:#F8FAFC;'
        'border-left:3px solid #CBD5E1;border-radius:4px;font-size:12px;line-height:1.55;">'
        f"{parts}</div>"
    )


def _badge(text: str, bg: str, fg: str) -> str:
    return (
        f'<span style="display:inline-block;padding:2px 8px;border-radius:999px;'
        f'background:{bg};color:{fg};font-size:11px;font-weight:600;vertical-align:middle;">'
        f"{_e(text)}</span>"
    )


def _section_card(num: str, title: str, body_html: str, badge_html: str = "") -> str:
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;'
        'margin-bottom:14px;border-collapse:separate;">'
        '<tr><td style="padding:16px 18px;">'
        '<div style="margin-bottom:10px;padding-bottom:8px;border-bottom:1px solid #F1F5F9;">'
        f'<span style="font-size:12px;font-weight:700;color:#0284C7;margin-right:6px;">{_e(num)}</span>'
        f'<span style="font-size:15px;font-weight:700;color:#0F172A;">{_e(title)}</span>'
        f'{(" " + badge_html) if badge_html else ""}'
        "</div>"
        f"{body_html}"
        "</td></tr></table>"
    )


def build_email_subject(report: Dict[str, Any], is_test: bool = False) -> str:
    date_bjt = report.get("date_bjt") or report.get("date") or ""
    counts = report.get("counts") or {}
    l1 = int(counts.get("l1", 0))
    picks = int(counts.get("focus_picks", 0))
    prefix = "【测试】" if is_test else ""
    tag = f"L1风险 {l1} · 重点关注 {picks}"
    return f"{prefix}QuantPilot AI 每日投研日报（{date_bjt} · {tag}）"


def render_daily_report_html(report: Dict[str, Any], public_base_url: str = "") -> str:
    """Render structured daily report dict into mobile-first inline-CSS HTML."""
    date_bjt = report.get("date_bjt") or report.get("date") or ""
    gen_bjt = report.get("generated_at_bjt") or report.get("generated_at") or ""
    cal_mode = report.get("calendar_mode") or "exchange_calendars"
    counts = report.get("counts") or {}

    # 1. Three-minute conclusion
    conc = report.get("three_minute_conclusion") or {}
    headline = conc.get("headline") or "多市场投研晨报已生成"
    bullets_html = "".join(
        f'<li style="margin:6px 0;color:#1E293B;font-size:14px;line-height:1.6;">{_e(b)}</li>'
        for b in (conc.get("bullets") or [])
    )
    sec1_body = (
        f'<div style="font-size:15px;font-weight:700;color:#0F172A;margin-bottom:8px;">{_e(headline)}</div>'
        f'<ul style="margin:0 0 6px 18px;padding:0;">{bullets_html}</ul>'
        f'{_provenance_html(conc.get("provenance"))}'
    )

    # 2. Markets performance & environment
    market_blocks: List[str] = []
    for m in report.get("markets") or []:
        label = m.get("label_zh") or m.get("market") or ""
        fresh = bool(m.get("fresh"))
        badge = (
            _badge("7×24 实时", "#ECFDF5", "#047857")
            if m.get("market") == "CRYPTO"
            else (_badge(f"交易日 {m.get('last_session') or ''}", "#EFF6FF", "#0369A1") if fresh else _badge("休市 · 不复述旧行情", "#F1F5F9", "#475569"))
        )
        if not fresh:
            inner = (
                f'<div style="font-size:13px;color:#475569;line-height:1.6;margin-top:6px;">'
                f'{_e(m.get("status_zh") or "非交易日休市")}；下一交易日：{_e(m.get("next_session") or "待定")}。'
                "</div>"
            )
        else:
            rows_html = []
            for q in m.get("quotes") or []:
                stale_tag = " · 报价滞后" if q.get("is_stale_quote") else ""
                if q.get("available"):
                    p_str = _fmt_price(q.get("price"), q.get("currency") or "USD", bool(q.get("is_index")))
                    c_str = _fmt_pct(q.get("change_percent"))
                    c_col = _pct_color(q.get("change_percent"))
                    src_txt = f"{q.get('source') or ''} · {q.get('quality_status') or ''}{stale_tag}"
                else:
                    p_str = "不可用"
                    c_str = "—"
                    c_col = "#94A3B8"
                    src_txt = "行情不可用"
                rows_html.append(
                    '<tr>'
                    f'<td style="padding:6px 4px;border-bottom:1px solid #F1F5F9;font-size:13px;color:#0F172A;font-weight:600;">{_e(q.get("name") or q.get("symbol"))} <span style="color:#64748B;font-weight:400;font-size:11px;">{_e(q.get("symbol"))}</span></td>'
                    f'<td style="padding:6px 4px;border-bottom:1px solid #F1F5F9;text-align:right;font-size:13px;font-variant-numeric:tabular-nums;color:#0F172A;">{_e(p_str)}</td>'
                    f'<td style="padding:6px 4px;border-bottom:1px solid #F1F5F9;text-align:right;font-size:13px;font-weight:600;font-variant-numeric:tabular-nums;color:{c_col};">{_e(c_str)}</td>'
                    f'<td style="padding:6px 4px;border-bottom:1px solid #F1F5F9;text-align:right;font-size:11px;color:#64748B;">{_e(src_txt)}</td>'
                    "</tr>"
                )
            inner = (
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:6px;border-collapse:collapse;">'
                + "".join(rows_html)
                + "</table>"
            )
            if m.get("environment_zh"):
                inner += f'<div style="margin-top:6px;font-size:13px;color:#334155;">{_e(m["environment_zh"])}</div>'
        market_blocks.append(
            '<div style="padding:10px 12px;border:1px solid #E2E8F0;border-radius:8px;margin-bottom:10px;">'
            f'<div><strong style="font-size:14px;color:#0F172A;margin-right:6px;">{_e(label)}</strong>{badge}</div>'
            f"{inner}"
            f'{_provenance_html(m.get("provenance"))}'
            "</div>"
        )
    sec2_body = "".join(market_blocks) or '<div style="font-size:13px;color:#64748B;">未启用覆盖市场。</div>'

    # 3. Global macro, rates, liquidity & news
    macro = report.get("macro") or {}
    macro_lines: List[str] = []
    for item in macro.get("metrics") or []:
        macro_lines.append(
            f'<div style="margin:4px 0;font-size:13px;color:#1E293B;"><strong>{_e(item.get("label"))}：</strong>{_e(item.get("value"))}</div>'
        )
    news_items = macro.get("headlines") or []
    if news_items:
        news_li = "".join(
            f'<li style="margin:4px 0;font-size:13px;color:#334155;">[{_e(n.get("sentiment_label_zh") or "中性")}] {_e(n.get("title"))} '
            f'<span style="color:#94A3B8;font-size:11px;">({_e(n.get("source"))} · {_e(n.get("published_at_bjt") or n.get("published_at") or "")})</span></li>'
            for n in news_items[:5]
        )
        macro_lines.append(f'<div style="margin-top:8px;font-size:12px;font-weight:700;color:#475569;">近期宏观/市场要闻</div><ul style="margin:4px 0 0 18px;padding:0;">{news_li}</ul>')
    sec3_body = "".join(macro_lines) + _provenance_html(macro.get("provenance"))

    # 4. Sectors & fund-flow proxies
    sec_data = report.get("sectors") or {}
    sec_parts: List[str] = []
    if sec_data.get("proxy_note"):
        sec_parts.append(f'<div style="font-size:12px;color:#64748B;margin-bottom:8px;">{_e(sec_data["proxy_note"])}</div>')
    for grp in sec_data.get("groups") or []:
        g_title = grp.get("label_zh") or grp.get("market") or ""
        if not grp.get("available"):
            sec_parts.append(f'<div style="font-size:13px;color:#475569;margin-bottom:6px;"><strong>{_e(g_title)}：</strong>{_e(grp.get("note") or "休市或数据不可用")}</div>')
            continue
        leaders = grp.get("leaders") or []
        laggards = grp.get("laggards") or []
        lead_str = "、".join(f"{x['name']}({x['symbol']} {_fmt_pct(x.get('change_percent'))})" for x in leaders)
        lag_str = "、".join(f"{x['name']}({x['symbol']} {_fmt_pct(x.get('change_percent'))})" for x in laggards)
        sec_parts.append(
            f'<div style="margin-bottom:8px;font-size:13px;color:#1E293B;line-height:1.6;">'
            f'<strong>{_e(g_title)}</strong><br/>'
            f'<span style="color:#059669;">领涨：</span>{_e(lead_str or "无")}<br/>'
            f'<span style="color:#DC2626;">领跌：</span>{_e(lag_str or "无")}'
            "</div>"
        )
    sec4_body = "".join(sec_parts) + _provenance_html(sec_data.get("provenance"))

    # 5. Watchlist & candidate pool changes
    wl = report.get("watchlist_changes") or {}
    if not wl.get("has_baseline"):
        wl_html = f'<div style="font-size:13px;color:#475569;">{_e(wl.get("summary_zh") or "首次建立对比基线。")}</div>'
    else:
        wl_rows = []
        for lbl, key, col in (
            ("新晋 L2 候选池", "newly_l2", "#0284C7"),
            ("新触发 L1 风险", "newly_l1", "#DC2626"),
            ("退出 L2 候选池", "exited_l2", "#D97706"),
            ("自选池新增", "added_symbols", "#059669"),
            ("自选池移除", "removed_symbols", "#64748B"),
        ):
            vals = wl.get(key) or []
            txt = "、".join(vals) if vals else "无变化"
            wl_rows.append(f'<div style="margin:4px 0;font-size:13px;"><span style="color:{col};font-weight:600;">{_e(lbl)}：</span>{_e(txt)}</div>')
        wl_html = f'<div style="font-size:12px;color:#64748B;margin-bottom:6px;">对比基线日：{_e(wl.get("baseline_date"))}</div>' + "".join(wl_rows)
    sec5_body = wl_html + _provenance_html(wl.get("provenance"))

    # 6. Focus Picks (0-5, evidence-backed)
    picks = report.get("focus_picks") or []
    if not picks:
        sec6_body = (
            '<div style="padding:12px;background:#F8FAFC;border:1px dashed #CBD5E1;border-radius:8px;font-size:13px;color:#475569;line-height:1.6;">'
            f'{_e(report.get("focus_picks_empty_reason_zh") or "今日无标的满足全部证据门槛，遵循宁缺毋滥原则，不强行凑数。")}'
            "</div>"
        )
    else:
        pick_cards = []
        for p in picks:
            plan = p.get("trade_plan") or {}
            ccy = p.get("currency") or "USD"
            fresh_note = "" if p.get("market_fresh", True) else " · 前收盘口径"
            detail_link = ""
            if public_base_url:
                url = f"{public_base_url.rstrip('/')}/stock/{p['symbol']}"
                detail_link = f' · <a href="{_e(url)}" style="color:#0284C7;text-decoration:none;">查看标的详情 →</a>'
            pick_cards.append(
                '<div style="padding:12px;border:1px solid #BAE6FD;background:#F0F9FF;border-radius:8px;margin-bottom:10px;">'
                f'<div style="font-size:14px;font-weight:700;color:#0F172A;">{_e(p["symbol"])} '
                f'{_badge(p.get("market_label_zh") or p.get("market") or "", "#E0F2FE", "#0369A1")}'
                f'<span style="font-weight:600;margin-left:8px;">{_e(_fmt_price(p.get("price"), ccy))} ({_e(_fmt_pct(p.get("change_pct")))}){_e(fresh_note)}</span></div>'
                f'<div style="margin-top:6px;font-size:12px;color:#334155;">'
                f'价值 {_e(p.get("investment_score"))} · 时机 {_e(p.get("timing_score"))} · 风险 {_e(p.get("risk_score"))} · 综合 {_e(p.get("composite_score"))}'
                f"{detail_link}</div>"
                f'<div style="margin-top:6px;font-size:13px;color:#0F172A;">'
                f'参考入场：<strong>{_e(_fmt_price(plan.get("entry_price"), ccy))}</strong> · '
                f'止损：<strong style="color:#DC2626;">{_e(_fmt_price(plan.get("stop_loss"), ccy))}</strong> · '
                f'第一目标：<strong style="color:#059669;">{_e(_fmt_price(plan.get("target_1"), ccy))}</strong> · '
                f'盈亏比：<strong>1:{_e(plan.get("risk_reward_ratio"))}</strong>'
                "</div>"
                f'{_provenance_html(p.get("provenance"))}'
                "</div>"
            )
        sec6_body = "".join(pick_cards)

    # 7. Opportunities, Risk Exits & Existing Holdings Risk
    opp = report.get("opportunities_and_risks") or {}
    opp_parts: List[str] = []
    # Holdings risks first (highest urgency)
    h_risks = opp.get("holding_risks") or []
    if h_risks:
        h_items = "".join(
            f'<div style="padding:8px 10px;border-left:3px solid #DC2626;background:#FEF2F2;border-radius:4px;margin-bottom:8px;font-size:13px;">'
            f'<strong style="color:#991B1B;">持仓风险 · {_e(h["symbol"])}</strong>（数量 {_e(h.get("quantity"))}，浮动盈亏 {_e(_fmt_pct(h.get("unrealized_pnl_pct")))}）：{_e(h.get("summary_zh"))}'
            f'{_provenance_html(h.get("provenance"))}</div>'
            for h in h_risks
        )
        opp_parts.append(f'<div style="font-size:13px;font-weight:700;color:#991B1B;margin-bottom:6px;">已有持仓风险 ({len(h_risks)})</div>{h_items}')
    else:
        opp_parts.append(f'<div style="font-size:13px;color:#475569;margin-bottom:8px;"><strong>已有持仓风险：</strong>{_e(opp.get("holdings_note_zh") or "暂无持仓风险触发。")}</div>')

    l1_list = opp.get("l1_exits") or []
    if l1_list:
        l1_items = "".join(
            f'<div style="padding:8px 10px;border:1px solid #FECACA;border-radius:6px;margin-bottom:8px;font-size:13px;">'
            f'<strong style="color:#DC2626;">[L1] {_e(s["symbol"])}</strong> {_e(_fmt_price(s.get("price"), s.get("currency") or "USD"))} ({_e(_fmt_pct(s.get("change_pct")))}) · 风险分 {_e(s.get("risk_score"))} · {_e(s.get("rationale"))}'
            f'{_provenance_html(s.get("provenance"))}</div>'
            for s in l1_list
        )
        opp_parts.append(f'<div style="font-size:13px;font-weight:700;color:#DC2626;margin:8px 0 6px;">L1 风险退出信号 ({len(l1_list)})</div>{l1_items}')
    else:
        opp_parts.append(f'<div style="font-size:13px;color:#475569;margin-bottom:8px;"><strong>L1 风险退出：</strong>{_e(opp.get("l1_empty_note_zh") or "无触发。")}</div>')

    l3_list = opp.get("l3_highlights") or []
    if l3_list:
        l3_rows = "".join(
            f'<li style="margin:3px 0;font-size:13px;color:#334155;"><strong>{_e(s["symbol"])}</strong> {_e(_fmt_price(s.get("price"), s.get("currency") or "USD"))} ({_e(_fmt_pct(s.get("change_pct")))}) · 综合 {_e(s.get("composite_score"))} · {_e(s.get("rationale"))}</li>'
            for s in l3_list[:6]
        )
        opp_parts.append(f'<div style="font-size:13px;font-weight:700;color:#475569;margin:8px 0 4px;">L3 观察池动态（前 {min(len(l3_list), 6)} 条）</div><ul style="margin:0 0 0 18px;padding:0;">{l3_rows}</ul>')
    sec7_body = "".join(opp_parts)

    # 8. Event Calendar (Earnings, Macro, Holidays, On-chain)
    cal = report.get("event_calendar") or {}
    cal_parts: List[str] = []
    if cal.get("macro_blackout_banner"):
        cal_parts.append(f'<div style="padding:8px 10px;background:#FFFBEB;border:1px solid #FDE68A;border-radius:6px;font-size:13px;color:#92400E;margin-bottom:8px;">{_e(cal["macro_blackout_banner"])}</div>')
    m_evs = cal.get("macro_events") or []
    if m_evs:
        li = "".join(
            f'<li style="margin:3px 0;font-size:13px;color:#1E293B;">{_e(ev.get("time_bjt") or ev.get("scheduled_at_utc"))} · <strong>{_e(ev.get("title_zh") or ev.get("title"))}</strong>'
            f'{("（预期 " + _e(ev["forecast"]) + " / 前值 " + _e(ev.get("previous") or "—") + "）") if ev.get("forecast") else ""}</li>'
            for ev in m_evs[:6]
        )
        cal_parts.append(f'<div style="font-size:12px;font-weight:700;color:#475569;">重磅宏观数据日历</div><ul style="margin:4px 0 8px 18px;padding:0;">{li}</ul>')
    else:
        cal_parts.append(f'<div style="font-size:13px;color:#64748B;margin-bottom:6px;">重磅宏观数据：{_e(cal.get("macro_note_zh") or "本周暂无高影响宏观事件或日历源暂不可用。")}</div>')
    e_evs = cal.get("earnings_upcoming") or []
    if e_evs:
        li = "".join(
            f'<li style="margin:3px 0;font-size:13px;color:#1E293B;"><strong>{_e(ev["symbol"])}</strong>：距财报 {_e(ev["days"])} 天（{_e(ev.get("action") or "")}）</li>'
            for ev in e_evs[:8]
        )
        cal_parts.append(f'<div style="font-size:12px;font-weight:700;color:#475569;">近 14 日财报日历</div><ul style="margin:4px 0 8px 18px;padding:0;">{li}</ul>')
    else:
        cal_parts.append('<div style="font-size:13px;color:#64748B;margin-bottom:6px;">近 14 日财报：监控池内暂无已披露临近财报。</div>')
    hols = cal.get("market_holidays") or []
    if hols:
        hol_str = "、".join(f"{h['label_zh']} {h['date']}" for h in hols)
        cal_parts.append(f'<div style="font-size:13px;color:#334155;margin-bottom:6px;"><strong>未来 7 日休市提醒：</strong>{_e(hol_str)}</div>')
    if cal.get("onchain_and_policy_note"):
        cal_parts.append(f'<div style="font-size:12px;color:#64748B;">{_e(cal["onchain_and_policy_note"])}</div>')
    sec8_body = "".join(cal_parts) + _provenance_html(cal.get("provenance"))

    # 9. Validated strategies, research findings, formal signals, drift & continue/retire governance
    strat = report.get("strategy_status") or {}
    sh = strat.get("shadow") or {}
    sl = strat.get("signal_ledger_30d") or {}
    rp = strat.get("risk_policy") or {}
    bots = strat.get("bots") or {}
    gov = strat.get("governance") or {}
    kill_badge = (
        '<span style="color:#DC2626;font-weight:700;">已激活</span>'
        if rp.get("kill_switch_active")
        else "未触发"
    )
    win_rate_txt = f"{sl['long_win_rate_pct']}%" if sl.get("long_win_rate_pct") is not None else "样本不足"
    brier_txt = sl.get("brier_score") if sl.get("brier_score") is not None else "样本不足"
    drift_val = sl.get("avg_expectation_drift_pct")
    drift_txt = f"{drift_val:+.2f}%" if drift_val is not None else "暂无已结算正式信号对比样本"

    ver_list = gov.get("verified_strategies") or []
    ver_html = (
        "".join(
            f'<li style="margin:2px 0;"><code>{_e(v["version_tag"])}</code> [{_e(v["lifecycle_state"])}] · '
            f'样本外 Sharpe <strong>{_e(v.get("oos_sharpe"))}</strong> · DSR {_e(v.get("dsr_pct"))}% · '
            f'PBO {_e(round(float(v["pbo"]) * 100, 1) if v.get("pbo") is not None else "—")}%</li>'
            for v in ver_list[:4]
        )
        if ver_list
        else '<li style="color:#64748B;">暂无通过 10+ 阶独立样本外验真的策略版本（未经验证候选均按研究用途严格隔离）。</li>'
    )

    exp_list = gov.get("recent_experiments") or []
    exp_html = (
        "、".join(
            f'{_e(ex["strategy_id"])}({_e(ex["symbol"])}·{_e(ex["experiment_type"])}→{_e(ex["status"])})'
            for ex in exp_list[:3]
        )
        if exp_list
        else "今日暂无新增回测/参数搜索试验"
    )
    rd_sum = gov.get("rd_agent_summary") or {}
    rd_hyps = rd_sum.get("latest_hypotheses") or []
    rd_note = (
        f' · RD-Agent 自动研发累计假设 {_e(rd_sum.get("total_hypotheses", 0))} 项（胜出影子候选 {_e(rd_sum.get("promoted_shadow_candidates", 0))} / 诚实淘汰 {_e(rd_sum.get("eliminated_or_rejected", 0))}）'
        + (
            "：" + "；".join(f'{_e(h["title_zh"])}→{_e(h["verdict"])}' for h in rd_hyps[:2])
            if rd_hyps
            else ""
        )
        if rd_sum.get("total_hypotheses", 0) > 0
        else ""
    )

    formal_sigs = gov.get("formal_signals") or []
    formal_html = (
        "".join(
            f'<li style="margin:2px 0;"><strong>{_e(fs["symbol"])}</strong> ({_e(fs["direction"])}) · '
            f'<code>{_e(fs["strategy_version_tag"])}</code>：{_e(fs.get("trigger_basis") or "")}</li>'
            for fs in formal_sigs[:4]
        )
        if formal_sigs
        else f'<li style="color:#64748B;">当前无已验真正式策略触发信号（另有 {_e(gov.get("research_candidates_active", 0))} 条研究候选信号仅归入观察池）。</li>'
    )

    drifts_list = gov.get("drift_warnings") or []
    drift_warn_html = (
        "".join(f'<div style="color:#B91C1C;margin-top:3px;">⚠ {_e(d["detail_zh"])}</div>' for d in drifts_list[:2])
        if drifts_list
        else "无策略失效或漂移超限熔断事件"
    )
    cont_tags = "、".join(_e(v["version_tag"]) for v in (gov.get("continue_research") or [])[:4]) or "无"
    ret_tags = "、".join(_e(v["version_tag"]) for v in (gov.get("retire_recommended") or [])[:4]) or "无"

    sec9_body = (
        '<div style="font-size:13px;color:#1E293B;line-height:1.7;">'
        f'<div><strong>风控与运行总览：</strong>模式 <code>{_e(rp.get("mode") or "READ_ONLY_PAPER")}</code> · '
        f'紧急熔断：{kill_badge} · 影子盘运行 {_e(sh.get("running_count", 0))} / 达毕业门槛 {_e(sh.get("graduation_ready_count", 0))} / 淘汰墓碑 {_e(sh.get("killed_count", 0))} · '
        f'策略 Bot 运行 {_e(bots.get("running", 0))}/{_e(bots.get("total", 0))}</div>'
        f'<div style="margin-top:6px;"><strong>① 已验证策略最新表现：</strong><ul style="margin:3px 0 6px 18px;padding:0;">{ver_html}</ul></div>'
        f'<div><strong>② 新发现策略研究与试验账本：</strong>累计记录参数/回测探索 N={_e(gov.get("total_trials_searched", 0))} 次 · 最近：{exp_html}{rd_note}</div>'
        f'<div style="margin-top:4px;"><strong>③ 正式策略信号（已隔离研究候选）：</strong><ul style="margin:3px 0 6px 18px;padding:0;">{formal_html}</ul></div>'
        f'<div><strong>④ 策略失效与风险预警：</strong>{drift_warn_html}</div>'
        f'<div style="margin-top:4px;"><strong>⑤ 实际信号收益 vs 历史预期偏差：</strong>均值偏差 <strong>{_e(drift_txt)}</strong> · '
        f'近 30 日记录 {_e(sl.get("total_records", 0))} 条 · 做多胜率 {_e(win_rate_txt)} · Brier 分 {_e(brier_txt)}</div>'
        f'<div style="margin-top:4px;"><strong>⑥ 策略继续研究 vs 淘汰建议：</strong>继续研究（{cont_tags}） | 建议淘汰/已停用（{ret_tags}）</div>'
        "</div>"
        + _provenance_html(strat.get("provenance"))
    )

    # 10. Action plan
    actions = report.get("action_plan") or []
    act_li = "".join(
        f'<li style="margin:6px 0;font-size:13px;color:#1E293B;line-height:1.6;">{_e(a)}</li>'
        for a in actions
    )
    sec10_body = f'<ol style="margin:0 0 0 18px;padding:0;">{act_li}</ol>'

    cal_warn = ""
    if cal_mode == "weekday_fallback":
        cal_warn = (
            '<div style="margin-top:8px;padding:8px 10px;background:#FFFBEB;border:1px solid #FDE68A;'
            'border-radius:6px;font-size:12px;color:#92400E;">日历降级提示：部分市场日期超出内置节假日表范围，已退回工作日判断。</div>'
        )
    cta_html = ""
    if public_base_url:
        href = f"{public_base_url.rstrip('/')}/signals?tab=brief"
        cta_html = (
            '<div style="text-align:center;margin:16px 0 8px;">'
            f'<a href="{_e(href)}" style="display:inline-block;padding:10px 20px;background:#0284C7;color:#FFFFFF;'
            'text-decoration:none;border-radius:8px;font-size:13px;font-weight:600;">在 QuantPilot 网页查看完整日报与历史记录</a></div>'
        )

    header = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="background:#0F172A;border-radius:12px;margin-bottom:14px;">'
        '<tr><td style="padding:18px 20px;color:#F8FAFC;">'
        '<div style="font-size:11px;letter-spacing:0.08em;text-transform:uppercase;color:#38BDF8;font-weight:700;">QUANTPILOT AI · 每日投研日报</div>'
        f'<div style="font-size:20px;font-weight:700;margin-top:4px;">{_e(date_bjt)} 晨报</div>'
        f'<div style="font-size:12px;color:#94A3B8;margin-top:6px;">生成时间：{_e(gen_bjt)} · '
        f'L1 风险 {_e(counts.get("l1", 0))} · 重点研究 {_e(counts.get("focus_picks", 0))} · 观察池 {_e(counts.get("l3", 0))} · '
        f'缺失 {_e(counts.get("failed", 0))}</div>'
        "</td></tr></table>"
    )

    footer = (
        '<div style="padding:12px 6px;font-size:11px;color:#64748B;line-height:1.6;">'
        f'<div>{_e(report.get("data_note") or "")}</div>'
        f"{cal_warn}"
        '<div style="margin-top:6px;">免责声明：本邮件由 QuantPilot AI 基于客观数据与固定规则生成，仅供个人研究参考，不构成任何投资建议或自动下单指令。</div>'
        "</div>"
    )

    sections = "".join(
        [
            _section_card("01", "三分钟核心投资结论", sec1_body),
            _section_card("02", "多市场表现与市场环境", sec2_body),
            _section_card("03", "全球宏观、利率、流动性与重大事件", sec3_body),
            _section_card("04", "热门行业、重点板块与资金流向代理", sec4_body),
            _section_card("05", "自选池与候选投资池变化", sec5_body),
            _section_card("06", f"值得重点研究的投资标的（{len(picks)} / 5 · 宁缺毋滥）", sec6_body),
            _section_card("07", "交易机会、风险退出与已有持仓风险", sec7_body),
            _section_card("08", "关键财报、经济数据与休市日历", sec8_body),
            _section_card("09", "量化策略有效性表现、信号治理与淘汰建议", sec9_body),
            _section_card("10", "今日关注事项与交易计划", sec10_body),
        ]
    )

    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"/>'
        '<meta name="viewport" content="width=device-width,initial-scale=1.0"/>'
        f"<title>{_e(build_email_subject(report))}</title></head>"
        '<body style="margin:0;padding:0;background:#F4F7FB;'
        'font-family:-apple-system,BlinkMacSystemFont,\'PingFang SC\',\'Microsoft YaHei\',\'Segoe UI\',Roboto,sans-serif;'
        'color:#0F172A;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F4F7FB;padding:16px 10px;">'
        '<tr><td align="center">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:640px;">'
        f"<tr><td>{header}{sections}{cta_html}{footer}</td></tr>"
        "</table></td></tr></table></body></html>"
    )


def render_daily_report_text(report: Dict[str, Any], public_base_url: str = "") -> str:
    """Plain-text companion matching the HTML email."""
    md = report.get("markdown") or ""
    if public_base_url:
        md += f"\n\n网页查看：{public_base_url.rstrip('/')}/signals?tab=brief"
    return md
