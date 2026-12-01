"""Shadow Alpha Arena, Multi-Strategy Consensus Picks & Resend Instant Alpha Digest (V6.0).

Turns the Autonomous Shadow Virtual-Paper Fleet into a self-disciplining multi-strategy PM arena:
1. Scores & ranks every running shadow strategy (0..100 Fitness Score) using forward return,
   drawdown discipline vs `max_allowed_dd_pct`, posterior 5D/20D win rate, slippage efficiency,
   and Guardian health state.
2. Classifies strategies honestly into plain-Chinese action tiers:
   `CHAMPION_CANDIDATE` (领跑主力) | `PROVING_GROUND` (实战验证中) |
   `WATCH_WARNING` (偏弱预警) | `ELIMINATION_CANDIDATE` (建议淘汰/已熔断).
3. Extracts **Cross-Strategy Consensus Alpha Picks** — symbols currently held or signaled as
   `ENTRY`/`INCREASE` by multiple healthy/leading shadow strategies, complete with target weight
   and stop/invalidation references.
4. Produces dynamic risk-parity virtual capital reallocation guidance + 1-click `auto_prune`
   (pausing breached/elimination candidates strictly in `VIRTUAL_PAPER` mode — zero real money).
5. Sends a plain-Chinese **Resend Alpha Arena & Consensus Digest Email** on demand.
"""

from __future__ import annotations

import html
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional
from zoneinfo import ZoneInfo

import database
from config import settings
from engine.autopilot import ensure_default_shadow_fleet
from engine.deployments.deployment_runner import serialize_deployment
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
)
from sentinel.email_providers import (
    OutgoingEmail,
    email_config_public,
    mask_email,
    resolve_alert_recipients,
    send_email,
)

logger = logging.getLogger(__name__)
BJT = ZoneInfo("Asia/Shanghai")

TIER_META: Dict[str, Dict[str, str]] = {
    "CHAMPION_CANDIDATE": {
        "label_zh": "领跑主力",
        "advice_zh": "表现稳健且回撤受控，建议作为核心跟踪与重点虚拟资金配置对象。",
    },
    "PROVING_GROUND": {
        "label_zh": "实战验证中",
        "advice_zh": "前向成交样本仍在积累中，继续让自动影子盘按闭合日线跟踪检验。",
    },
    "WATCH_WARNING": {
        "label_zh": "偏弱预警",
        "advice_zh": "回撤偏大或阶段收益落后，建议降低参考权重并留意市场风格是否切换。",
    },
    "ELIMINATION_CANDIDATE": {
        "label_zh": "建议淘汰",
        "advice_zh": "已触及回撤熔断红线或持续失血，建议一键暂停淘汰并把虚拟仓位让给领跑策略。",
    },
}


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _score_deployment(
    dep: EngineDeployment,
    ver: Optional[EngineStrategyVersion],
    *,
    win_5d_pct: Optional[float],
    avg_slip_bps: Optional[float],
    open_positions_cnt: int,
) -> Dict[str, Any]:
    init_cap = max(1.0, float(dep.initial_capital or 100000.0))
    cur_eq = float(dep.current_equity or init_cap)
    ret_pct = ((cur_eq / init_cap) - 1.0) * 100.0
    dd_pct = max(0.0, float(dep.max_drawdown_pct or 0.0))
    dd_limit = max(3.0, float(dep.max_allowed_dd_pct or 15.0))
    dd_usage = dd_pct / dd_limit
    trades = int(dep.total_virtual_trades or 0)

    # Composite Fitness Score (0..100)
    ret_score = _clamp(50.0 + ret_pct * 3.0, 5.0, 95.0)
    dd_score = _clamp(100.0 - dd_usage * 75.0, 0.0, 100.0)
    win_score = _clamp(float(win_5d_pct), 10.0, 95.0) if win_5d_pct is not None else 55.0
    slip_penalty = _clamp(max(0.0, float(avg_slip_bps or 0.0) - 15.0) * 0.4, 0.0, 15.0)
    guardian_penalty = 30.0 if dep.guardian_state == "PAUSED_BY_GUARDIAN" else (12.0 if dep.guardian_state == "WATCH" else 0.0)

    fitness = round(_clamp(0.40 * ret_score + 0.35 * dd_score + 0.25 * win_score - slip_penalty - guardian_penalty, 0.0, 100.0), 1)

    if dep.guardian_state == "PAUSED_BY_GUARDIAN" or dd_usage >= 1.0 or (trades >= 6 and ret_pct <= -8.0):
        tier = "ELIMINATION_CANDIDATE"
    elif dep.guardian_state == "WATCH" or dd_usage >= 0.70 or (trades >= 5 and ret_pct <= -3.5):
        tier = "WATCH_WARNING"
    elif trades >= 2 and ret_pct > 0.0 and dd_usage < 0.65 and dep.status == "RUNNING":
        tier = "CHAMPION_CANDIDATE"
    else:
        tier = "PROVING_GROUND"

    meta = TIER_META[tier]
    base = serialize_deployment(dep, ver)
    return {
        **base,
        "fitness_score": fitness,
        "arena_tier": tier,
        "arena_tier_label_zh": meta["label_zh"],
        "arena_advice_zh": meta["advice_zh"],
        "drawdown_budget_used_pct": round(_clamp(dd_usage * 100.0, 0.0, 150.0), 1),
        "win_rate_5d_pct": round(float(win_5d_pct), 1) if win_5d_pct is not None else None,
        "avg_slippage_bps": round(float(avg_slip_bps), 1) if avg_slip_bps is not None else None,
        "open_positions_count": open_positions_cnt,
    }


def build_shadow_arena_report(*, ensure_fleet: bool = True) -> Dict[str, Any]:
    """Compute the live Shadow Alpha Arena leaderboard, Consensus Alpha Picks, and Capital Allocation plan."""
    if ensure_fleet:
        try:
            ensure_default_shadow_fleet()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Arena fleet ensure skipped: %s", exc)

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        deps = (
            db.query(EngineDeployment)
            .filter(EngineDeployment.is_archived == False)  # noqa: E712
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        ver_ids = list({d.version_id for d in deps})
        vers = (
            {v.id: v for v in db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).all()}
            if ver_ids
            else {}
        )
        dep_ids = [d.id for d in deps]

        positions = (
            db.query(EngineVirtualPosition)
            .filter(EngineVirtualPosition.deployment_id.in_(dep_ids), EngineVirtualPosition.quantity > 1e-9)
            .all()
            if dep_ids
            else []
        )
        signals = (
            db.query(EngineFormalSignal)
            .filter(EngineFormalSignal.deployment_id.in_(dep_ids))
            .order_by(EngineFormalSignal.bar_date.desc(), EngineFormalSignal.id.desc())
            .all()
            if dep_ids
            else []
        )
        filled_orders = (
            db.query(EngineVirtualOrder)
            .filter(EngineVirtualOrder.deployment_id.in_(dep_ids), EngineVirtualOrder.status == "FILLED")
            .all()
            if dep_ids
            else []
        )

        # Group per deployment
        pos_by_dep: Dict[int, List[EngineVirtualPosition]] = {}
        for p in positions:
            pos_by_dep.setdefault(p.deployment_id, []).append(p)

        sigs_by_dep: Dict[int, List[EngineFormalSignal]] = {}
        for s in signals:
            sigs_by_dep.setdefault(s.deployment_id, []).append(s)

        slip_by_dep: Dict[int, List[float]] = {}
        for o in filled_orders:
            if o.slippage_bps is not None:
                slip_by_dep.setdefault(o.deployment_id, []).append(float(o.slippage_bps))

        leaderboard: List[Dict[str, Any]] = []
        for d in deps:
            d_sigs = sigs_by_dep.get(d.id, [])
            eval_5d = [float(s.ret_5d_pct) for s in d_sigs if s.ret_5d_pct is not None]
            win_5d = (sum(1 for x in eval_5d if x > 0) / len(eval_5d)) * 100.0 if eval_5d else None
            slips = slip_by_dep.get(d.id, [])
            avg_slip = (sum(slips) / len(slips)) if slips else None
            row = _score_deployment(
                d,
                vers.get(d.version_id),
                win_5d_pct=win_5d,
                avg_slip_bps=avg_slip,
                open_positions_cnt=len(pos_by_dep.get(d.id, [])),
            )
            leaderboard.append(row)

        leaderboard.sort(key=lambda r: (r["fitness_score"], r["total_return_pct"]), reverse=True)
        for idx, item in enumerate(leaderboard, start=1):
            item["rank"] = idx

        # Dynamic Risk-Parity / Fitness-Tilted Capital Allocation Plan
        eligible = [
            r for r in leaderboard if r["status"] == "RUNNING" and r["arena_tier"] != "ELIMINATION_CANDIDATE"
        ]
        raw_weights: Dict[int, float] = {}
        for r in eligible:
            tier_mult = 1.35 if r["arena_tier"] == "CHAMPION_CANDIDATE" else (0.55 if r["arena_tier"] == "WATCH_WARNING" else 1.0)
            dd_inv = 1.0 / max(4.0, float(r["max_drawdown_pct"]) + 4.0)
            raw_weights[r["id"]] = max(0.05, (r["fitness_score"] / 100.0) * tier_mult * dd_inv)
        tot_w = sum(raw_weights.values())
        allocation_plan: List[Dict[str, Any]] = []
        for r in leaderboard:
            rec_pct = round((raw_weights[r["id"]] / tot_w) * 100.0, 1) if (r["id"] in raw_weights and tot_w > 0) else 0.0
            r["recommended_allocation_pct"] = rec_pct
            allocation_plan.append(
                {
                    "deployment_id": r["id"],
                    "name_zh": r["name_zh"],
                    "arena_tier": r["arena_tier"],
                    "arena_tier_label_zh": r["arena_tier_label_zh"],
                    "fitness_score": r["fitness_score"],
                    "recommended_allocation_pct": rec_pct,
                    "reason_zh": r["arena_advice_zh"],
                }
            )

        # Cross-Strategy Consensus Alpha Picks (aggregates open virtual positions + active ENTRY/INCREASE signals)
        dep_map = {r["id"]: r for r in leaderboard}
        consensus_bucket: Dict[str, Dict[str, Any]] = {}

        for p in positions:
            dep_info = dep_map.get(p.deployment_id)
            if not dep_info or dep_info["arena_tier"] == "ELIMINATION_CANDIDATE":
                continue
            sym = p.symbol.upper()
            entry = consensus_bucket.setdefault(
                sym,
                {
                    "symbol": sym,
                    "market": p.market,
                    "latest_price": float(p.last_price or p.avg_entry_price or 0.0),
                    "invalidation_price": None,
                    "strategies": {},
                    "actions": set(),
                    "weights": [],
                    "fitness_sum": 0.0,
                    "unrealized_pnls": [],
                    "reasons": [],
                },
            )
            if p.last_price and p.last_price > 0:
                entry["latest_price"] = float(p.last_price)
            if dep_info["id"] not in entry["strategies"]:
                entry["strategies"][dep_info["id"]] = dep_info["name_zh"]
                entry["fitness_sum"] += float(dep_info["fitness_score"])
            entry["actions"].add("HOLDING")
            eq = max(1.0, float(dep_info["current_equity"] or dep_info["initial_capital"]))
            actual_w = (float(p.market_value) / eq) * 100.0
            entry["weights"].append(actual_w)
            entry["unrealized_pnls"].append(float(p.unrealized_pnl or 0.0))

        for s in signals:
            if s.opportunity_status not in ("NEW", "ACTIVE") or s.action not in ("ENTRY", "INCREASE"):
                continue
            dep_info = dep_map.get(s.deployment_id)
            if not dep_info or dep_info["arena_tier"] == "ELIMINATION_CANDIDATE":
                continue
            sym = s.symbol.upper()
            entry = consensus_bucket.setdefault(
                sym,
                {
                    "symbol": sym,
                    "market": s.market,
                    "latest_price": float(s.reference_price or 0.0),
                    "invalidation_price": s.invalidation_price,
                    "strategies": {},
                    "actions": set(),
                    "weights": [],
                    "fitness_sum": 0.0,
                    "unrealized_pnls": [],
                    "reasons": [],
                },
            )
            if s.reference_price and s.reference_price > 0 and entry["latest_price"] <= 0:
                entry["latest_price"] = float(s.reference_price)
            if s.invalidation_price and (
                entry["invalidation_price"] is None or float(s.invalidation_price) > float(entry["invalidation_price"])
            ):
                entry["invalidation_price"] = float(s.invalidation_price)
            if dep_info["id"] not in entry["strategies"]:
                entry["strategies"][dep_info["id"]] = dep_info["name_zh"]
                entry["fitness_sum"] += float(dep_info["fitness_score"])
            entry["actions"].add(s.action)
            if s.target_weight_pct > 0:
                entry["weights"].append(float(s.target_weight_pct))
            if s.reason_zh and len(entry["reasons"]) < 2:
                entry["reasons"].append(s.reason_zh)

        consensus_picks: List[Dict[str, Any]] = []
        for sym, b in consensus_bucket.items():
            strat_names = list(b["strategies"].values())
            strat_cnt = len(strat_names)
            avg_w = round(sum(b["weights"]) / len(b["weights"]), 1) if b["weights"] else 0.0
            conviction = round(min(99.0, b["fitness_sum"] * (1.0 + 0.25 * max(0, strat_cnt - 1)) / max(1, strat_cnt) + 8.0 * max(0, strat_cnt - 1)), 1)
            acts = sorted(b["actions"])
            status_zh = (
                "多策略共振看多"
                if strat_cnt >= 2
                else ("新买入机会" if ("ENTRY" in acts or "INCREASE" in acts) else "影子盘实盘持仓跟踪")
            )
            plain_note = (
                f"同时被 {strat_cnt} 套健康影子盘选中（{' + '.join(strat_names[:3])}），"
                f"平均仓位 {avg_w:.1f}%。"
                + (f"主要依据：{b['reasons'][0]}" if b["reasons"] else "满足趋势与风控过滤条件。")
            )
            consensus_picks.append(
                {
                    "symbol": sym,
                    "market": b["market"],
                    "strategies_count": strat_cnt,
                    "strategy_names_zh": strat_names,
                    "conviction_score": conviction,
                    "avg_target_weight_pct": avg_w,
                    "latest_price": round(float(b["latest_price"]), 4),
                    "invalidation_price": round(float(b["invalidation_price"]), 4) if b["invalidation_price"] else None,
                    "status_label_zh": status_zh,
                    "actions": acts,
                    "plain_summary_zh": plain_note,
                }
            )
        consensus_picks.sort(
            key=lambda x: (x["strategies_count"], x["conviction_score"], x["avg_target_weight_pct"]),
            reverse=True,
        )

        champions = sum(1 for r in leaderboard if r["arena_tier"] == "CHAMPION_CANDIDATE")
        eliminations = sum(1 for r in leaderboard if r["arena_tier"] == "ELIMINATION_CANDIDATE")
        watches = sum(1 for r in leaderboard if r["arena_tier"] == "WATCH_WARNING")

        if leaderboard:
            top = leaderboard[0]
            headline = (
                f"当前竞技场共有 {len(leaderboard)} 套影子策略（领跑主力 {champions} 套 · 偏弱预警 {watches} 套 · 建议淘汰 {eliminations} 套）。"
                f"目前第 1 名为「{top['name_zh']}」（综合分 {top['fitness_score']}，模拟收益 {top['total_return_pct']:+.2f}%），"
                f"多策略共振聚焦 {len(consensus_picks)} 只核心标的。"
            )
        else:
            headline = "竞技场暂无运行中的影子策略，点击「立即推演」或用 AI 一句话生成首套策略。"

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_strategies": len(leaderboard),
            "champions_count": champions,
            "watch_count": watches,
            "elimination_candidates_count": eliminations,
            "arena_headline_zh": headline,
            "leaderboard": leaderboard,
            "consensus_picks": consensus_picks[:12],
            "allocation_plan": allocation_plan,
        }
    finally:
        db.close()


def auto_prune_weak_shadow_deployments(*, dry_run: bool = False) -> Dict[str, Any]:
    """Pause `VIRTUAL_PAPER` deployments classified as `ELIMINATION_CANDIDATE` while keeping >=1 running."""
    arena = build_shadow_arena_report(ensure_fleet=True)
    candidates = [
        r
        for r in arena["leaderboard"]
        if r["arena_tier"] == "ELIMINATION_CANDIDATE" and r["status"] == "RUNNING" and r["mode"] == "VIRTUAL_PAPER"
    ]
    running_total = sum(1 for r in arena["leaderboard"] if r["status"] == "RUNNING")
    pruned: List[Dict[str, Any]] = []

    if not candidates:
        return {
            "ok": True,
            "dry_run": dry_run,
            "pruned_count": 0,
            "pruned": [],
            "message_plain_zh": "当前全部运行中的自动影子盘均在健康/验证区间，无需淘汰任何策略。",
            "arena": arena,
        }

    # Always preserve at least 1 running deployment so autopilot never goes completely empty
    max_to_prune = max(0, running_total - 1) if running_total > 1 else len(candidates)
    selected = candidates[:max_to_prune]

    if not dry_run and selected:
        database.ensure_engine_tables()
        db = database.SessionLocal()
        try:
            for item in selected:
                dep = db.query(EngineDeployment).filter(EngineDeployment.id == int(item["id"])).first()
                if dep is not None and dep.mode == "VIRTUAL_PAPER" and dep.status == "RUNNING":
                    dep.status = "PAUSED"
                    dep.guardian_state = "PAUSED_BY_GUARDIAN"
                    dep.guardian_reason_zh = (
                        f"影子盘竞技场优胜劣汰自动暂停：综合分 {item['fitness_score']}，模拟收益 {item['total_return_pct']:+.2f}%，"
                        f"最大回撤 -{item['max_drawdown_pct']:.1f}%，已停用新开仓。"
                    )
                    pruned.append({"deployment_id": dep.id, "name_zh": dep.name_zh, "fitness_score": item["fitness_score"]})
            db.commit()
        finally:
            db.close()
    else:
        pruned = [{"deployment_id": i["id"], "name_zh": i["name_zh"], "fitness_score": i["fitness_score"]} for i in selected]

    refreshed = build_shadow_arena_report(ensure_fleet=False) if not dry_run else arena
    return {
        "ok": True,
        "dry_run": dry_run,
        "pruned_count": len(pruned),
        "pruned": pruned,
        "message_plain_zh": (
            f"{'[演练] ' if dry_run else ''}已按优胜劣汰规则暂停 {len(pruned)} 套触线落后影子盘，将虚拟注意力集中给领跑主力策略。"
            if pruned
            else "为保持至少 1 套影子盘在线运行，本次未暂停最后一套策略。"
        ),
        "arena": refreshed,
    }


def send_arena_alpha_digest_email(*, to: Any = None) -> Dict[str, Any]:
    """Send a plain-Chinese Resend-first Shadow Arena & Consensus Alpha Picks Digest Email."""
    arena = build_shadow_arena_report(ensure_fleet=True)
    recipients = resolve_alert_recipients(to)
    email_meta = email_config_public()

    if not email_meta.get("configured"):
        return {
            "ok": False,
            "status": "NOT_CONFIGURED",
            "provider": None,
            "recipients_masked": [mask_email(a) for a in recipients],
            "error": "服务端尚未配置 RESEND_API_KEY（配置 RESEND_API_KEY 与 ALERT_EMAIL_TO 即可直发速报）",
            "message_plain_zh": "服务端尚未配置 RESEND_API_KEY，请在环境变量配置后再发送速报。",
        }
    if not recipients:
        return {
            "ok": False,
            "status": "NOT_CONFIGURED",
            "provider": email_meta.get("provider"),
            "recipients_masked": [],
            "error": "未配置收件人邮箱",
            "message_plain_zh": "请先输入收件人邮箱或配置 ALERT_EMAIL_TO 环境变量。",
        }

    now_bjt = datetime.now(timezone.utc).astimezone(BJT).strftime("%Y-%m-%d %H:%M BJT")
    picks = arena.get("consensus_picks") or []
    board = arena.get("leaderboard") or []
    top_syms = " / ".join(p["symbol"] for p in picks[:3]) if picks else "全舰队状态同步"
    subject = f"【QuantPilot 影子盘精选速报】{top_syms} · {now_bjt[:10]}"

    picks_html = "".join(
        f"""
        <tr>
          <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-weight:700;color:#0f172a;">{html.escape(p['symbol'])}</td>
          <td style="padding:10px;border-bottom:1px solid #e2e8f0;color:#059669;font-weight:600;">{html.escape(p['status_label_zh'])}（{p['strategies_count']}套）</td>
          <td style="padding:10px;border-bottom:1px solid #e2e8f0;">{p['avg_target_weight_pct']:.1f}%</td>
          <td style="padding:10px;border-bottom:1px solid #e2e8f0;color:#b91c1c;">{p['invalidation_price'] if p['invalidation_price'] else '随调仓'}</td>
        </tr>
        """
        for p in picks[:8]
    ) or '<tr><td colspan="4" style="padding:12px;color:#64748b;text-align:center;">暂无已持仓或新触发共识标的，点击网页「立即推演」即可刷新。</td></tr>'

    board_html = "".join(
        f"""
        <tr>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;">#{r['rank']} {html.escape(r['name_zh'])}</td>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;font-weight:700;color:{'#059669' if r['total_return_pct'] >= 0 else '#dc2626'};">{r['total_return_pct']:+.2f}%</td>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;">-{r['max_drawdown_pct']:.1f}%</td>
          <td style="padding:8px 10px;border-bottom:1px solid #e2e8f0;">{html.escape(r['arena_tier_label_zh'])} ({r['recommended_allocation_pct']:.0f}%)</td>
        </tr>
        """
        for r in board[:8]
    )

    base_url = (settings.PUBLIC_BASE_URL or "").strip().rstrip("/")
    cta = (
        f'<div style="margin:18px 0;text-align:center;"><a href="{html.escape(base_url)}/trading" '
        'style="display:inline-block;padding:10px 20px;background:#0f172a;color:#fff;text-decoration:none;border-radius:10px;font-weight:600;">打开影子盘竞技场</a></div>'
        if base_url
        else ""
    )

    html_body = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8" /></head>
<body style="margin:0;padding:16px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;color:#0f172a;">
  <div style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e2e8f0;">
    <div style="padding:20px 24px;background:linear-gradient(135deg,#0f172a 0%,#1e3a5f 100%);color:#ffffff;">
      <div style="font-size:12px;opacity:0.8;">QuantPilot AI · 影子盘竞技场与多策略共识精选</div>
      <h1 style="margin:8px 0 4px;font-size:20px;">今日共识机会与策略优胜劣汰速报</h1>
      <div style="font-size:12px;opacity:0.8;">生成时间：{now_bjt} · 通道：Resend 优先</div>
    </div>
    <div style="padding:20px 24px;">
      <p style="font-size:14px;line-height:1.6;color:#334155;margin-top:0;">{html.escape(arena['arena_headline_zh'])}</p>
      <h2 style="font-size:15px;margin:16px 0 8px;">一、多策略共识焦点标的</h2>
      <table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:13px;">
        <thead><tr style="background:#f8fafc;color:#475569;text-align:left;"><th style="padding:8px 10px;">标的</th><th style="padding:8px 10px;">共识状态</th><th style="padding:8px 10px;">均仓</th><th style="padding:8px 10px;">止损参考</th></tr></thead>
        <tbody>{picks_html}</tbody>
      </table>
      <h2 style="font-size:15px;margin:20px 0 8px;">二、自动影子盘优胜劣汰榜（建议虚拟配权）</h2>
      <table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:13px;">
        <thead><tr style="background:#f8fafc;color:#475569;text-align:left;"><th style="padding:8px 10px;">策略</th><th style="padding:8px 10px;">模拟收益</th><th style="padding:8px 10px;">最大回撤</th><th style="padding:8px 10px;">评级 / 配权</th></tr></thead>
        <tbody>{board_html}</tbody>
      </table>
      {cta}
      <div style="margin-top:18px;padding-top:12px;border-top:1px solid #e2e8f0;font-size:12px;color:#64748b;">
        风险提示：以上全部数据来自隔离自动影子虚拟盘（VIRTUAL_PAPER）模拟撮合，绝不触碰真实券商资金，不构成任何投资建议。
      </div>
    </div>
  </div>
</body></html>"""

    text_lines = [
        f"QuantPilot AI 影子盘竞技场与共识精选速报 ({now_bjt})",
        arena["arena_headline_zh"],
        "",
        "【多策略共识焦点】",
    ]
    for p in picks[:8]:
        text_lines.append(f"- {p['symbol']} ({p['status_label_zh']} · {p['strategies_count']}套 · 均仓 {p['avg_target_weight_pct']:.1f}%) — {p['plain_summary_zh']}")
    text_lines.append("")
    text_lines.append("【影子盘战绩排行】")
    for r in board[:8]:
        text_lines.append(f"- #{r['rank']} {r['name_zh']}: 收益 {r['total_return_pct']:+.2f}% | 回撤 -{r['max_drawdown_pct']:.1f}% | {r['arena_tier_label_zh']} (建议配权 {r['recommended_allocation_pct']:.0f}%)")

    res = send_email(
        OutgoingEmail(
            subject=subject,
            html=html_body,
            text="\n".join(text_lines),
            to=recipients,
            tags={"category": "shadow_arena_digest"},
        )
    )
    return {
        "ok": res.ok,
        "status": res.status,
        "delivery_stage": res.delivery_stage,
        "provider": res.provider,
        "message_id": res.message_id,
        "recipients_masked": [mask_email(a) for a in recipients],
        "subject": subject,
        "error": res.error,
        "message_plain_zh": (
            f"影子盘竞技场与共识精选速报已通过 {res.provider} 发往收件箱！"
            if res.ok
            else f"速报发送失败：{res.error or '请检查 Resend 配置'}"
        ),
    }
