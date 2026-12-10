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
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

import database
from config import settings
from engine.autopilot import DEFAULT_SHADOW_FLEET, ensure_default_shadow_fleet, load_shadow_fleet_benchmarks
from engine.deployments.deployment_runner import serialize_deployment
from engine.portfolio_validator import compute_pairwise_return_correlation, extract_daily_return_series
from models.engine_models import (
    EngineArenaAuditEvent,
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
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

EVENT_TYPE_LABELS_ZH: Dict[str, str] = {
    "AUTO_ELIMINATE": "自动淘汰暂停",
    "AUTO_PROMOTE": "自动晋级入场",
    "COOLDOWN_TICK": "冷静期观察",
    "GUARDRAIL_BLOCKED": "护栏拦截保护",
    "MANUAL_PRUNE": "手动优胜劣汰",
}

MARKET_GROUP_LABELS_ZH: Dict[str, str] = {
    "US": "美股",
    "CRYPTO": "加密现货",
    "HK": "港股",
    "CN": "A 股",
}

DEFENSIVE_CASH_PARKING_SYMBOLS = frozenset(
    {"SGOV", "SHY", "BIL", "USFR", "TFLO", "511010.SH", "511880.SH"}
)

# A 5-day horizon score is only meaningful after enough resolved forward outcomes.
# Before this floor the arena must say "still collecting evidence" instead of filling
# missing win-rate input with a neutral constant.
MIN_ARENA_EVIDENCE_SIGNALS = 10


def _strategy_family_identity(ver: Optional[EngineStrategyVersion], deployment_id: int) -> tuple[str, str]:
    """Return a stable family id plus display label without merging independently coded logic."""
    template_id = str(getattr(ver, "template_id", "") or "").strip()
    for spec in DEFAULT_SHADOW_FLEET:
        if str(spec.get("template_id") or "").strip() == template_id:
            family = str(spec.get("strategy_family") or "").strip()
            if family:
                return f"family:{family}", str(spec.get("strategy_family_zh") or family)
    code_hash = str(getattr(ver, "code_hash", "") or "").strip()
    if code_hash:
        return f"logic:{code_hash}", str(getattr(ver, "name_zh", "") or template_id or "独立策略逻辑")
    return f"deployment:{deployment_id}", str(getattr(ver, "name_zh", "") or f"策略实例 {deployment_id}")

ARENA_GOVERNANCE_GUARDRAILS: Dict[str, Any] = {
    "scope": "VIRTUAL_PAPER_ONLY",
    "scope_label_zh": "严格仅限隔离影子虚拟盘（绝不触碰实盘）",
    "cooldown_days": 3,
    "min_per_market_floor": 1,
    "max_active_cap": 10,
    "max_corr_threshold": 0.75,
    "require_pass_verdict": True,
    "require_2x_cost_survival": True,
}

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
    win_5d_sample_size: int,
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

    evidence_ready = (
        trades >= MIN_ARENA_EVIDENCE_SIGNALS
        and win_5d_sample_size >= MIN_ARENA_EVIDENCE_SIGNALS
        and win_5d_pct is not None
    )

    # Composite Fitness Score (0..100) is intentionally null until every input has
    # enough forward evidence. A neutral fallback would make empty strategies look
    # measured and create identical rankings with no user value.
    fitness: Optional[float] = None
    if evidence_ready:
        ret_score = _clamp(50.0 + ret_pct * 3.0, 5.0, 95.0)
        dd_score = _clamp(100.0 - dd_usage * 75.0, 0.0, 100.0)
        win_score = _clamp(float(win_5d_pct), 10.0, 95.0)
        slip_penalty = _clamp(max(0.0, float(avg_slip_bps or 0.0) - 15.0) * 0.4, 0.0, 15.0)
        guardian_penalty = (
            30.0
            if dep.guardian_state == "PAUSED_BY_GUARDIAN"
            else (12.0 if dep.guardian_state == "WATCH" else 0.0)
        )
        fitness = round(
            _clamp(
                0.40 * ret_score
                + 0.35 * dd_score
                + 0.25 * win_score
                - slip_penalty
                - guardian_penalty,
                0.0,
                100.0,
            ),
            1,
        )

    if dep.guardian_state == "PAUSED_BY_GUARDIAN" or dd_usage >= 1.0 or (trades >= 6 and ret_pct <= -8.0):
        tier = "ELIMINATION_CANDIDATE"
    elif dep.guardian_state == "WATCH" or dd_usage >= 0.70 or (trades >= 5 and ret_pct <= -3.5):
        tier = "WATCH_WARNING"
    elif evidence_ready and ret_pct > 0.0 and dd_usage < 0.65 and dep.status == "RUNNING":
        tier = "CHAMPION_CANDIDATE"
    else:
        tier = "PROVING_GROUND"

    meta = TIER_META[tier]
    evidence_note = (
        f"已积累 {win_5d_sample_size}/{MIN_ARENA_EVIDENCE_SIGNALS} 笔 5 日结算样本"
        if evidence_ready
        else (
            f"5 日结算信号 {win_5d_sample_size}/{MIN_ARENA_EVIDENCE_SIGNALS}、"
            f"虚拟成交 {trades}/{MIN_ARENA_EVIDENCE_SIGNALS}；双门槛未满，暂不计分"
        )
    )
    base = serialize_deployment(dep, ver)
    family_id, family_zh = _strategy_family_identity(ver, int(dep.id))
    return {
        **base,
        "strategy_instance_id": int(dep.id),
        "strategy_family_id": family_id,
        "strategy_family_zh": family_zh,
        "logic_fingerprint": str(getattr(ver, "code_hash", "") or ""),
        "fitness_score": fitness,
        "fitness_evidence_ready": evidence_ready,
        "fitness_evidence_status_zh": evidence_note,
        "fitness_evidence_sample_size": win_5d_sample_size,
        "fitness_evidence_min_samples": MIN_ARENA_EVIDENCE_SIGNALS,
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
        except Exception as exc:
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
                win_5d_sample_size=len(eval_5d),
                avg_slip_bps=avg_slip,
                open_positions_cnt=len(pos_by_dep.get(d.id, [])),
            )
            leaderboard.append(row)

        leaderboard.sort(
            key=lambda r: (
                r["fitness_score"] is not None,
                float(r["fitness_score"] or -1.0),
                float(r["total_return_pct"] or 0.0),
            ),
            reverse=True,
        )
        ranked_idx = 0
        for item in leaderboard:
            if item["fitness_score"] is None:
                item["rank"] = None
            else:
                ranked_idx += 1
                item["rank"] = ranked_idx

        # Dynamic Risk-Parity / Fitness-Tilted Capital Allocation Plan
        eligible = [
            r
            for r in leaderboard
            if r["status"] == "RUNNING"
            and r["arena_tier"] != "ELIMINATION_CANDIDATE"
            and r["fitness_score"] is not None
        ]
        raw_weights: Dict[int, float] = {}
        for r in eligible:
            tier_mult = 1.35 if r["arena_tier"] == "CHAMPION_CANDIDATE" else (0.55 if r["arena_tier"] == "WATCH_WARNING" else 1.0)
            dd_inv = 1.0 / max(4.0, float(r["max_drawdown_pct"]) + 4.0)
            raw_weights[r["id"]] = max(
                0.05,
                (float(r["fitness_score"]) / 100.0) * tier_mult * dd_inv,
            )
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
                    "reason_zh": (
                        r["arena_advice_zh"]
                        if r["fitness_score"] is not None
                        else f"{r['fitness_evidence_status_zh']}；暂不参与建议配权。"
                    ),
                }
            )

        # Cross-Strategy Consensus Alpha Picks (aggregates open virtual positions + active ENTRY/INCREASE signals)
        dep_map = {r["id"]: r for r in leaderboard}
        consensus_bucket: Dict[str, Dict[str, Any]] = {}

        def _touch_consensus(
            entry: Dict[str, Any],
            dep_info: Dict[str, Any],
            action: str,
            *,
            weight_pct: Optional[float] = None,
        ) -> None:
            family_id = str(dep_info.get("strategy_family_id") or f"deployment:{dep_info['id']}")
            family_zh = str(dep_info.get("strategy_family_zh") or dep_info.get("name_zh") or family_id)
            entry["families"][family_id] = family_zh
            if dep_info.get("fitness_score") is not None:
                entry["family_fitness"][family_id] = max(
                    float(entry["family_fitness"].get(family_id, 0.0)),
                    float(dep_info["fitness_score"]),
                )
            entry["family_instances"].setdefault(family_id, set()).add(int(dep_info["id"]))
            entry["actions"].add(action)

            instance_id = int(dep_info["id"])
            contribution = entry["contributions"].setdefault(
                instance_id,
                {
                    "deployment_id": instance_id,
                    "strategy_name_zh": dep_info["name_zh"],
                    "strategy_family_id": family_id,
                    "strategy_family_zh": family_zh,
                    "actions": set(),
                    "weights": [],
                },
            )
            contribution["actions"].add(action)
            if weight_pct is not None and float(weight_pct) > 0:
                contribution["weights"].append(float(weight_pct))
                entry["weights"].append(float(weight_pct))

        def _new_consensus_bucket(
            *,
            market: str,
            latest_price: float,
            invalidation_price: Optional[float],
        ) -> Dict[str, Any]:
            return {
                "market": market,
                "latest_price": float(latest_price or 0.0),
                "invalidation_price": invalidation_price,
                "strategies": {},
                "families": {},
                "family_fitness": {},
                "family_instances": {},
                "contributions": {},
                "actions": set(),
                "weights": [],
                "unrealized_pnls": [],
                "reasons": [],
            }

        for p in positions:
            dep_info = dep_map.get(p.deployment_id)
            if not dep_info or dep_info["arena_tier"] == "ELIMINATION_CANDIDATE":
                continue
            sym = p.symbol.upper()
            entry = consensus_bucket.setdefault(
                sym,
                _new_consensus_bucket(
                    market=p.market,
                    latest_price=float(p.last_price or p.avg_entry_price or 0.0),
                    invalidation_price=None,
                ),
            )
            if p.last_price and p.last_price > 0:
                entry["latest_price"] = float(p.last_price)
            eq = max(1.0, float(dep_info["current_equity"] or dep_info["initial_capital"]))
            actual_w = (float(p.market_value) / eq) * 100.0
            entry["strategies"][dep_info["id"]] = dep_info["name_zh"]
            _touch_consensus(entry, dep_info, "HOLDING", weight_pct=actual_w)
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
                _new_consensus_bucket(
                    market=s.market,
                    latest_price=float(s.reference_price or 0.0),
                    invalidation_price=s.invalidation_price,
                ),
            )
            if s.reference_price and s.reference_price > 0 and entry["latest_price"] <= 0:
                entry["latest_price"] = float(s.reference_price)
            if s.invalidation_price and (
                entry["invalidation_price"] is None or float(s.invalidation_price) > float(entry["invalidation_price"])
            ):
                entry["invalidation_price"] = float(s.invalidation_price)
            entry["strategies"][dep_info["id"]] = dep_info["name_zh"]
            _touch_consensus(
                entry,
                dep_info,
                s.action,
                weight_pct=float(s.target_weight_pct or 0.0),
            )
            if s.reason_zh and len(entry["reasons"]) < 2:
                entry["reasons"].append(s.reason_zh)

        consensus_picks: List[Dict[str, Any]] = []
        defensive_cash_parking: List[Dict[str, Any]] = []
        for sym, b in consensus_bucket.items():
            family_names = list(b["families"].values())
            family_count = len(b["families"])
            instance_count = len(b["contributions"])
            contributions = []
            for item in b["contributions"].values():
                contributions.append(
                    {
                        **{k: v for k, v in item.items() if k not in {"actions", "weights"}},
                        "actions": sorted(item["actions"]),
                        "avg_weight_pct": round(sum(item["weights"]) / len(item["weights"]), 1)
                        if item["weights"]
                        else 0.0,
                        "deduplicated_into_family": len(b["family_instances"].get(item["strategy_family_id"], set())) > 1,
                    }
                )
            contributions.sort(key=lambda x: (x["strategy_family_id"], x["deployment_id"]))
            avg_w = round(sum(b["weights"]) / len(b["weights"]), 1) if b["weights"] else 0.0
            family_fitness_sum = sum(float(v) for v in b["family_fitness"].values())
            conviction = round(
                min(
                    99.0,
                    family_fitness_sum * (1.0 + 0.25 * max(0, family_count - 1)) / max(1, family_count)
                    + 8.0 * max(0, family_count - 1),
                ),
                1,
            )
            acts = sorted(b["actions"])
            if sym in DEFENSIVE_CASH_PARKING_SYMBOLS:
                defensive_cash_parking.append(
                    {
                        "symbol": sym,
                        "market": b["market"],
                        "family_count": family_count,
                        "instance_count": instance_count,
                        "avg_target_weight_pct": avg_w,
                        "latest_price": round(float(b["latest_price"]), 4),
                        "actions": acts,
                        "status_label_zh": "防御性现金停泊，不计入主动多头共振",
                        "contributions": contributions,
                    }
                )
                continue
            status_zh = (
                "多策略共振看多"
                if family_count >= 2
                else ("单家族买入观察" if ("ENTRY" in acts or "INCREASE" in acts) else "单家族持仓跟踪")
            )
            plain_note = (
                f"来自 {family_count} 个独立策略家族、{instance_count} 个健康影子实例"
                f"（{instance_count - family_count} 个同家族实例已去重；{' + '.join(family_names[:3])}），"
                f"平均仓位 {avg_w:.1f}%。"
                + (f"主要依据：{b['reasons'][0]}" if b["reasons"] else "满足趋势与风控过滤条件。")
            )
            consensus_picks.append(
                {
                    "symbol": sym,
                    "market": b["market"],
                    "strategies_count": family_count,
                    "strategy_instance_count": instance_count,
                    "deduplicated_instance_count": max(0, instance_count - family_count),
                    "strategy_names_zh": family_names,
                    "contributions": contributions,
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

        scored = [r for r in leaderboard if r["fitness_score"] is not None]
        if scored:
            top = scored[0]
            headline = (
                f"当前竞技场共有 {len(leaderboard)} 套影子策略（领跑主力 {champions} 套 · 偏弱预警 {watches} 套 · 建议淘汰 {eliminations} 套）。"
                f"目前第 1 名为「{top['name_zh']}」（综合分 {top['fitness_score']}，模拟收益 {top['total_return_pct']:+.2f}%），"
                f"多策略共振聚焦 {len(consensus_picks)} 只核心标的。"
            )
        elif leaderboard:
            headline = (
                f"当前竞技场共有 {len(leaderboard)} 套影子策略（建议淘汰 {eliminations} 套）。"
                f"所有策略均未达到至少 {MIN_ARENA_EVIDENCE_SIGNALS} 笔 5 日结算样本，"
                "系统暂不计算综合分、不排名、不建议虚拟配权，继续按闭合行情积累前向证据。"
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
            "defensive_cash_parking_signals": defensive_cash_parking[:12],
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
                    fitness_label = (
                        f"{float(item['fitness_score']):.1f}"
                        if item["fitness_score"] is not None
                        else "待样本"
                    )
                    reason_zh = (
                        f"影子盘竞技场优胜劣汰自动暂停：综合分 {fitness_label}，模拟收益 {item['total_return_pct']:+.2f}%，"
                        f"最大回撤 -{item['max_drawdown_pct']:.1f}%，已停用新开仓。"
                    )
                    dep.guardian_reason_zh = reason_zh
                    mkt = infer_market_group(dep.universe_ref, dep.benchmark_symbol)
                    db.add(
                        EngineArenaAuditEvent(
                            event_type="MANUAL_PRUNE",
                            deployment_id=dep.id,
                            version_id=dep.version_id,
                            market_group=mkt,
                            strategy_name_zh=str(dep.name_zh)[:160],
                            reason_zh=reason_zh,
                            metrics_json=json.dumps(
                                {
                                    "fitness_score": item["fitness_score"],
                                    "total_return_pct": item["total_return_pct"],
                                    "max_drawdown_pct": item["max_drawdown_pct"],
                                },
                                ensure_ascii=False,
                            ),
                            trigger_source="manual_auto_prune",
                        )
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

    recent_audit_items = list_arena_audit_events(limit=5).get("items") or []
    audit_html = ""
    if recent_audit_items:
        audit_rows = "".join(
            f"<tr>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e2e8f0;font-weight:600;'>{html.escape(ev['event_type_label_zh'])}</td>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e2e8f0;'>{html.escape(ev['strategy_name_zh'])}</td>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e2e8f0;color:#475569;'>{html.escape(ev['reason_zh'])}</td>"
            f"</tr>"
            for ev in recent_audit_items
        )
        audit_html = (
            '<h2 style="font-size:15px;margin:20px 0 8px;">三、无人值守赛马守护日志（严格仅限影子虚拟盘）</h2>'
            '<table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:12px;">'
            '<thead><tr style="background:#f8fafc;color:#475569;text-align:left;">'
            '<th style="padding:7px 10px;">动作</th><th style="padding:7px 10px;">策略</th><th style="padding:7px 10px;">护栏说明</th>'
            f"</tr></thead><tbody>{audit_rows}</tbody></table>"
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
      {audit_html}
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
    if recent_audit_items:
        text_lines.append("")
        text_lines.append("【无人值守赛马守护日志】")
        for ev in recent_audit_items:
            text_lines.append(f"- [{ev['event_type_label_zh']}] {ev['strategy_name_zh']}: {ev['reason_zh']}")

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


def _safe_json_loads(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def infer_market_group(
    universe_ref: Optional[str],
    benchmark_symbol: Optional[str],
    params: Optional[Mapping[str, Any]] = None,
) -> str:
    """Resolve canonical market group (`US` | `CRYPTO` | `HK` | `CN`) for per-market floor protection."""
    if isinstance(params, Mapping):
        mg = str(params.get("market_group") or "").strip().upper()
        if mg in ("US", "CRYPTO", "HK", "CN"):
            return mg
    uref = str(universe_ref or "").strip().upper()
    bench = str(benchmark_symbol or "").strip().upper()
    if "CRYPTO" in uref or bench.endswith("-USDT") or bench.endswith("-USD"):
        return "CRYPTO"
    if uref.startswith("POOL:HK") or bench.endswith(".HK"):
        return "HK"
    if uref.startswith("POOL:CN") or bench.endswith(".SH") or bench.endswith(".SZ"):
        return "CN"
    return "US"


def serialize_arena_audit_event(ev: EngineArenaAuditEvent) -> Dict[str, Any]:
    etype = str(ev.event_type or "COOLDOWN_TICK").upper()
    mkt = str(ev.market_group or "US").upper()
    return {
        "id": ev.id,
        "event_type": etype,
        "event_type_label_zh": EVENT_TYPE_LABELS_ZH.get(etype, etype),
        "deployment_id": ev.deployment_id,
        "version_id": ev.version_id,
        "market_group": mkt,
        "market_group_label_zh": MARKET_GROUP_LABELS_ZH.get(mkt, mkt),
        "strategy_name_zh": ev.strategy_name_zh,
        "reason_zh": ev.reason_zh,
        "metrics": _safe_json_loads(ev.metrics_json, {}),
        "trigger_source": ev.trigger_source,
        "created_at": ev.created_at.replace(tzinfo=timezone.utc).isoformat() if ev.created_at else None,
    }


def list_arena_audit_events(
    *,
    limit: int = 50,
    event_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Return chronological persisted Shadow Arena governance audit log + active institutional guardrails."""
    database.ensure_engine_tables()
    eff_limit = max(1, min(int(limit or 50), 200))
    db = database.SessionLocal()
    try:
        q = db.query(EngineArenaAuditEvent)
        if event_type:
            q = q.filter(EngineArenaAuditEvent.event_type == str(event_type).strip().upper())
        rows = q.order_by(EngineArenaAuditEvent.id.desc()).limit(eff_limit).all()
        items = [serialize_arena_audit_event(r) for r in rows]
        counts = {
            "AUTO_ELIMINATE": sum(1 for it in items if it["event_type"] == "AUTO_ELIMINATE"),
            "AUTO_PROMOTE": sum(1 for it in items if it["event_type"] == "AUTO_PROMOTE"),
            "COOLDOWN_TICK": sum(1 for it in items if it["event_type"] == "COOLDOWN_TICK"),
            "GUARDRAIL_BLOCKED": sum(1 for it in items if it["event_type"] == "GUARDRAIL_BLOCKED"),
            "MANUAL_PRUNE": sum(1 for it in items if it["event_type"] == "MANUAL_PRUNE"),
        }
        return {
            "count": len(items),
            "counts_by_type": counts,
            "guardrails": dict(ARENA_GOVERNANCE_GUARDRAILS),
            "items": items,
        }
    finally:
        db.close()


def _load_deployment_return_series(
    db: Any,
    dep_id: int,
    ver: Optional[EngineStrategyVersion],
    bench_manifest: Mapping[str, Any],
    override_returns: Optional[Mapping[str, pd.Series]] = None,
) -> Optional[pd.Series]:
    """Load daily return series for a deployment or version from valuations, override map, or empirical manifest."""
    if override_returns:
        for key in (f"dep:{dep_id}", f"ver:{ver.id}" if ver else "", str(ver.template_id or "") if ver else ""):
            if key and key in override_returns and override_returns[key] is not None and len(override_returns[key]) >= 5:
                return override_returns[key]

    vals = (
        db.query(EngineVirtualValuation)
        .filter(EngineVirtualValuation.deployment_id == int(dep_id))
        .order_by(EngineVirtualValuation.bar_date.asc())
        .all()
    )
    if len(vals) >= 16:
        curve = [{"date": v.bar_date, "equity": float(v.equity)} for v in vals]
        rets = extract_daily_return_series(curve)
        if len(rets) >= 15:
            return rets

    if ver is not None and ver.template_id:
        strat_bm = (bench_manifest.get("strategies") or {}).get(ver.template_id)
        if isinstance(strat_bm, Mapping) and strat_bm.get("equity_curve"):
            rets = extract_daily_return_series(strat_bm["equity_curve"])
            if len(rets) >= 15:
                return rets
    return None


def _load_version_return_series(
    db: Any,
    ver: EngineStrategyVersion,
    bench_manifest: Mapping[str, Any],
    override_returns: Optional[Mapping[str, pd.Series]] = None,
) -> Optional[pd.Series]:
    if override_returns:
        for key in (f"ver:{ver.id}", str(ver.template_id or "")):
            if key and key in override_returns and override_returns[key] is not None and len(override_returns[key]) >= 5:
                return override_returns[key]

    # Check if version has any existing deployment valuations
    dep_ids = [
        r[0]
        for r in db.query(EngineDeployment.id)
        .filter(EngineDeployment.version_id == ver.id)
        .order_by(EngineDeployment.id.desc())
        .limit(3)
        .all()
    ]
    for did in dep_ids:
        vals = (
            db.query(EngineVirtualValuation)
            .filter(EngineVirtualValuation.deployment_id == int(did))
            .order_by(EngineVirtualValuation.bar_date.asc())
            .all()
        )
        if len(vals) >= 16:
            rets = extract_daily_return_series([{"date": v.bar_date, "equity": float(v.equity)} for v in vals])
            if len(rets) >= 15:
                return rets

    if ver.template_id:
        strat_bm = (bench_manifest.get("strategies") or {}).get(ver.template_id)
        if isinstance(strat_bm, Mapping) and strat_bm.get("equity_curve"):
            rets = extract_daily_return_series(strat_bm["equity_curve"])
            if len(rets) >= 15:
                return rets
    return None


def _max_pairwise_corr_with_active(
    cand_ver: EngineStrategyVersion,
    cand_rets: Optional[pd.Series],
    active_entries: Sequence[Dict[str, Any]],
    bench_corr_matrix: Mapping[str, Mapping[str, Any]],
) -> tuple[Optional[float], Optional[str]]:
    """Compute maximum absolute pairwise daily return correlation against all active running deployments."""
    max_abs: Optional[float] = None
    worst_name: Optional[str] = None
    cand_tpl = str(cand_ver.template_id or "").strip()

    for act in active_entries:
        corr_val: Optional[float] = None
        if cand_rets is not None and act.get("returns") is not None:
            corr_val = compute_pairwise_return_correlation(cand_rets, act["returns"], min_overlap=10)
        if corr_val is None and cand_tpl and act.get("template_id"):
            row = bench_corr_matrix.get(cand_tpl)
            if isinstance(row, Mapping) and act["template_id"] in row and row[act["template_id"]] is not None:
                try:
                    corr_val = float(row[act["template_id"]])
                except (TypeError, ValueError):
                    corr_val = None
        if corr_val is not None:
            abs_c = abs(float(corr_val))
            if max_abs is None or abs_c > max_abs:
                max_abs = round(abs_c, 4)
                worst_name = str(act.get("name_zh") or f"#{act.get('deployment_id')}")
    return max_abs, worst_name


def run_arena_governance_cycle(
    *,
    trigger_source: str = "autopilot_cron",
    dry_run: bool = False,
    max_active_cap: int = 10,
    cooldown_days: int = 3,
    max_corr_threshold: float = 0.75,
    check_date: Optional[str] = None,
    ensure_fleet: bool = False,
    override_returns: Optional[Mapping[str, pd.Series]] = None,
) -> Dict[str, Any]:
    """Run unattended institutional-guardrail Shadow Arena auto-elimination & auto-promotion cycle (V7.2).

    Strict hard guardrails (enforced exclusively on `mode == 'VIRTUAL_PAPER'`, ZERO live trading impact):
    1. Cooldown >= `cooldown_days` (default 3) consecutive `ELIMINATION_CANDIDATE` check days before pausing.
    2. Per-market floor protection: never pause the last running `VIRTUAL_PAPER` strategy in a market group.
    3. Auto-promotion requires `verdict == 'PASS'`, 2x cost survival (when measured), AND max pairwise return
       correlation `< max_corr_threshold` (default 0.75) against all running strategies.
    4. Active virtual-paper fleet hard cap `<= max_active_cap` (default 10) — only promotes into freed slots.
    5. Every elimination, promotion, cooldown tick, and guardrail block is persisted to `EngineArenaAuditEvent`.
    """
    database.ensure_engine_tables()
    eff_cap = max(1, min(int(max_active_cap or 10), 20))
    eff_cooldown = max(1, min(int(cooldown_days or 3), 14))
    eff_corr_limit = max(0.30, min(float(max_corr_threshold or 0.75), 0.99))
    eff_date = (str(check_date or "").strip()[:10]) or datetime.now(timezone.utc).astimezone(BJT).strftime("%Y-%m-%d")

    arena = build_shadow_arena_report(ensure_fleet=ensure_fleet)
    board_by_id = {int(r["id"]): r for r in (arena.get("leaderboard") or [])}
    bench_manifest = load_shadow_fleet_benchmarks()
    bench_corr_matrix = bench_manifest.get("correlation_matrix") or {}

    eliminated: List[Dict[str, Any]] = []
    promoted: List[Dict[str, Any]] = []
    cooldown_ticks: List[Dict[str, Any]] = []
    guardrail_blocks: List[Dict[str, Any]] = []
    recorded_events: List[Dict[str, Any]] = []

    db = database.SessionLocal()
    try:
        vp_deps = (
            db.query(EngineDeployment)
            .filter(
                EngineDeployment.is_archived.is_(False),
                EngineDeployment.mode == "VIRTUAL_PAPER",
            )
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        ver_ids = list({d.version_id for d in vp_deps})
        vers_by_id: Dict[int, EngineStrategyVersion] = (
            {v.id: v for v in db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).all()}
            if ver_ids
            else {}
        )

        def _dep_market(d: EngineDeployment) -> str:
            v = vers_by_id.get(d.version_id)
            p = _safe_json_loads(v.params_json, {}) if v else {}
            return infer_market_group(d.universe_ref, d.benchmark_symbol, p)

        def _add_audit(
            *,
            event_type: str,
            deployment_id: Optional[int],
            version_id: Optional[int],
            market_group: str,
            strategy_name_zh: str,
            reason_zh: str,
            metrics: Dict[str, Any],
        ) -> None:
            ev_dict = {
                "event_type": event_type,
                "event_type_label_zh": EVENT_TYPE_LABELS_ZH.get(event_type, event_type),
                "deployment_id": deployment_id,
                "version_id": version_id,
                "market_group": market_group,
                "market_group_label_zh": MARKET_GROUP_LABELS_ZH.get(market_group, market_group),
                "strategy_name_zh": strategy_name_zh,
                "reason_zh": reason_zh,
                "metrics": metrics,
                "trigger_source": trigger_source,
            }
            recorded_events.append(ev_dict)
            if not dry_run:
                db.add(
                    EngineArenaAuditEvent(
                        event_type=event_type,
                        deployment_id=deployment_id,
                        version_id=version_id,
                        market_group=market_group[:24],
                        strategy_name_zh=strategy_name_zh[:160],
                        reason_zh=reason_zh,
                        metrics_json=json.dumps(metrics, ensure_ascii=False),
                        trigger_source=str(trigger_source or "autopilot_cron")[:48],
                    )
                )

        running_vp = [d for d in vp_deps if d.status == "RUNNING"]
        running_by_market: Dict[str, int] = {}
        for d in running_vp:
            mk = _dep_market(d)
            running_by_market[mk] = running_by_market.get(mk, 0) + 1

        # Process worst-scoring running deployments first so the best strategy in a market gets floor protection
        running_vp_sorted = sorted(
            running_vp,
            key=lambda d: (
                float((board_by_id.get(d.id) or {}).get("fitness_score") or -1.0),
                float((board_by_id.get(d.id) or {}).get("total_return_pct", 0.0)),
            ),
        )

        eliminated_version_ids: set[int] = set()
        for dep in running_vp_sorted:
            row = board_by_id.get(dep.id)
            if not row:
                continue
            mkt = _dep_market(dep)
            tier = str(row.get("arena_tier") or "PROVING_GROUND")
            prev_days = int(getattr(dep, "consecutive_elim_days", 0) or 0)
            prev_check = str(getattr(dep, "last_elim_check_date", "") or "")

            if tier != "ELIMINATION_CANDIDATE":
                if not dry_run and (prev_days != 0 or prev_check != eff_date):
                    dep.consecutive_elim_days = 0
                    dep.last_elim_check_date = eff_date
                continue

            if prev_check == eff_date:
                new_days = max(1, prev_days)
            else:
                new_days = prev_days + 1
            if not dry_run:
                dep.consecutive_elim_days = new_days
                dep.last_elim_check_date = eff_date

            fitness_label = (
                f"{float(row['fitness_score']):.1f}"
                if row["fitness_score"] is not None
                else "待样本"
            )
            metric_snap = {
                "check_date": eff_date,
                "consecutive_elim_days": new_days,
                "cooldown_days": eff_cooldown,
                "fitness_score": row["fitness_score"],
                "total_return_pct": row["total_return_pct"],
                "max_drawdown_pct": row["max_drawdown_pct"],
            }

            if new_days < eff_cooldown:
                rsn = (
                    f"连续第 {new_days}/{eff_cooldown} 个巡检日触发淘汰观察（综合分 {fitness_label}，"
                    f"模拟收益 {row['total_return_pct']:+.2f}%，最大回撤 -{row['max_drawdown_pct']:.1f}%），冷静期内暂不暂停。"
                )
                cooldown_ticks.append(
                    {
                        "deployment_id": dep.id,
                        "name_zh": dep.name_zh,
                        "market_group": mkt,
                        "consecutive_elim_days": new_days,
                        "cooldown_days": eff_cooldown,
                    }
                )
                _add_audit(
                    event_type="COOLDOWN_TICK",
                    deployment_id=dep.id,
                    version_id=dep.version_id,
                    market_group=mkt,
                    strategy_name_zh=dep.name_zh,
                    reason_zh=rsn,
                    metrics=metric_snap,
                )
                continue

            # Reached >= cooldown_days -> enforce per-market floor protection
            if running_by_market.get(mkt, 0) <= 1:
                rsn = (
                    f"虽已连续 {new_days} 日处于淘汰观察区间，但为当前 {MARKET_GROUP_LABELS_ZH.get(mkt, mkt)} 市场仅存 1 套"
                    f"运行中的影子策略，触发分市场保底护栏予以保留（不清空该市场）。"
                )
                guardrail_blocks.append(
                    {
                        "guardrail": "PER_MARKET_FLOOR",
                        "deployment_id": dep.id,
                        "name_zh": dep.name_zh,
                        "market_group": mkt,
                        "reason_zh": rsn,
                    }
                )
                _add_audit(
                    event_type="GUARDRAIL_BLOCKED",
                    deployment_id=dep.id,
                    version_id=dep.version_id,
                    market_group=mkt,
                    strategy_name_zh=dep.name_zh,
                    reason_zh=rsn,
                    metrics={**metric_snap, "guardrail": "PER_MARKET_FLOOR"},
                )
                continue

            # Safe to auto-eliminate strictly in VIRTUAL_PAPER mode
            rsn = (
                f"连续 {new_days} 个巡检日达到淘汰条件（综合分 {fitness_label}，模拟收益 {row['total_return_pct']:+.2f}%，"
                f"最大回撤 -{row['max_drawdown_pct']:.1f}%），无人值守赛马守护已自动暂停该虚拟影子盘并释放槽位。"
            )
            if not dry_run:
                dep.status = "PAUSED"
                dep.guardian_state = "PAUSED_BY_GUARDIAN"
                dep.guardian_reason_zh = rsn
            running_by_market[mkt] = max(0, running_by_market.get(mkt, 1) - 1)
            eliminated_version_ids.add(int(dep.version_id))
            eliminated.append(
                {
                    "deployment_id": dep.id,
                    "version_id": dep.version_id,
                    "name_zh": dep.name_zh,
                    "market_group": mkt,
                    "consecutive_elim_days": new_days,
                    "fitness_score": row["fitness_score"],
                }
            )
            _add_audit(
                event_type="AUTO_ELIMINATE",
                deployment_id=dep.id,
                version_id=dep.version_id,
                market_group=mkt,
                strategy_name_zh=dep.name_zh,
                reason_zh=rsn,
                metrics=metric_snap,
            )

        # ------------------------------------------------------------------
        # Phase B: Auto-Promotion (PASS + 2x cost + correlation < 0.75 + active <= cap)
        # ------------------------------------------------------------------
        still_running_vp = [
            d
            for d in vp_deps
            if (d.status == "RUNNING" and not (dry_run and any(e["deployment_id"] == d.id for e in eliminated)))
        ]
        active_vp_count = len(still_running_vp)
        active_version_ids = {int(d.version_id) for d in still_running_vp}
        breached_version_ids = {
            int(d.version_id)
            for d in vp_deps
            if d.guardian_state in ("PAUSED_BY_GUARDIAN", "RETIRED")
        } | eliminated_version_ids

        if active_vp_count < eff_cap:
            active_entries: List[Dict[str, Any]] = []
            for d in still_running_vp:
                v = vers_by_id.get(d.version_id)
                active_entries.append(
                    {
                        "deployment_id": d.id,
                        "version_id": d.version_id,
                        "template_id": v.template_id if v else None,
                        "name_zh": d.name_zh,
                        "returns": _load_deployment_return_series(db, d.id, v, bench_manifest, override_returns),
                    }
                )

            # 不信任库里的 verdict 副本：每次晋级前按服务端证据重新评估。
            from engine.strategy_verdict import evaluate_version_rows

            candidate_versions = (
                db.query(EngineStrategyVersion)
                .filter(EngineStrategyVersion.is_archived.is_(False))
                .order_by(EngineStrategyVersion.id.asc())
                .all()
            )
            evaluated = evaluate_version_rows(candidate_versions)
            pass_versions = [
                ver
                for ver in candidate_versions
                if (evaluated.get(int(ver.id)) or {}).get("verdict") == "PASS"
                and (evaluated.get(int(ver.id)) or {}).get("formal_eligible") is True
            ]

            eligible_cands: List[tuple[float, EngineStrategyVersion]] = []
            for ver in pass_versions:
                if int(ver.id) in active_version_ids or int(ver.id) in breached_version_ids:
                    continue
                oos_m = _safe_json_loads(ver.metrics_oos_json, {})
                oos_sh = float(oos_m.get("sharpe_ratio") or 0.0) if isinstance(oos_m, Mapping) else 0.0
                eligible_cands.append((oos_sh, ver))

            eligible_cands.sort(key=lambda pair: (pair[0], pair[1].id), reverse=True)

            for oos_sh, cand_ver in eligible_cands:
                if active_vp_count >= eff_cap:
                    break
                cand_params = _safe_json_loads(cand_ver.params_json, {})
                cand_mkt = infer_market_group(cand_ver.universe_ref, cand_ver.benchmark_symbol, cand_params)
                full_m = _safe_json_loads(cand_ver.metrics_full_json, {})
                c2x_info = full_m.get("cost_stress_2x") if isinstance(full_m, Mapping) else None
                if isinstance(c2x_info, Mapping) and c2x_info.get("survives_2x_cost") is False:
                    rsn = "晋级拦截：候选策略在 2× 交易成本压力测试下未存活，不符合无人值守晋级门槛。"
                    guardrail_blocks.append(
                        {
                            "guardrail": "COST_STRESS_2X_FAIL",
                            "version_id": cand_ver.id,
                            "name_zh": cand_ver.name_zh,
                            "market_group": cand_mkt,
                            "reason_zh": rsn,
                        }
                    )
                    _add_audit(
                        event_type="GUARDRAIL_BLOCKED",
                        deployment_id=None,
                        version_id=cand_ver.id,
                        market_group=cand_mkt,
                        strategy_name_zh=cand_ver.name_zh,
                        reason_zh=rsn,
                        metrics={"guardrail": "COST_STRESS_2X_FAIL", "oos_sharpe": round(oos_sh, 3)},
                    )
                    continue

                cand_rets = _load_version_return_series(db, cand_ver, bench_manifest, override_returns)
                max_corr, corr_peer = _max_pairwise_corr_with_active(
                    cand_ver, cand_rets, active_entries, bench_corr_matrix
                )
                if max_corr is not None and max_corr >= eff_corr_limit:
                    rsn = (
                        f"晋级拦截：候选策略与在跑策略「{corr_peer}」日收益相关性 {max_corr:.2f} ≥ 阈值 {eff_corr_limit:.2f}，"
                        f"拒绝同质化拥挤入场。"
                    )
                    guardrail_blocks.append(
                        {
                            "guardrail": "HIGH_CORRELATION",
                            "version_id": cand_ver.id,
                            "name_zh": cand_ver.name_zh,
                            "market_group": cand_mkt,
                            "max_abs_corr": max_corr,
                            "peer_name_zh": corr_peer,
                            "reason_zh": rsn,
                        }
                    )
                    _add_audit(
                        event_type="GUARDRAIL_BLOCKED",
                        deployment_id=None,
                        version_id=cand_ver.id,
                        market_group=cand_mkt,
                        strategy_name_zh=cand_ver.name_zh,
                        reason_zh=rsn,
                        metrics={
                            "guardrail": "HIGH_CORRELATION",
                            "max_abs_corr": max_corr,
                            "corr_threshold": eff_corr_limit,
                            "peer_name_zh": corr_peer,
                            "oos_sharpe": round(oos_sh, 3),
                        },
                    )
                    continue

                # Eligible to auto-promote into freed VIRTUAL_PAPER slot
                new_dep_id: Optional[int] = None
                corr_desc = f"{max_corr:.2f}" if max_corr is not None else "低/未知"
                rsn = (
                    f"候选策略通过三段实证 PASS（OOS 夏普 {oos_sh:.2f}），与在跑舰队最大日收益相关性 {corr_desc} < {eff_corr_limit:.2f}，"
                    f"无人值守守护已自动晋级填补影子虚拟盘空位（在跑 {active_vp_count + 1}/{eff_cap}）。"
                )
                if not dry_run:
                    existing_paused = (
                        db.query(EngineDeployment)
                        .filter(
                            EngineDeployment.version_id == cand_ver.id,
                            EngineDeployment.mode == "VIRTUAL_PAPER",
                            EngineDeployment.is_archived.is_(False),
                        )
                        .first()
                    )
                    if existing_paused is not None:
                        existing_paused.status = "RUNNING"
                        existing_paused.guardian_state = "HEALTHY"
                        existing_paused.guardian_reason_zh = rsn
                        existing_paused.consecutive_elim_days = 0
                        existing_paused.last_elim_check_date = eff_date
                        db.flush()
                        new_dep_id = int(existing_paused.id)
                    else:
                        new_dep = EngineDeployment(
                            name_zh=str(cand_ver.name_zh)[:140],
                            version_id=cand_ver.id,
                            mode="VIRTUAL_PAPER",
                            universe_ref=str(cand_ver.universe_ref or "pool:US")[:160],
                            benchmark_symbol=str(cand_ver.benchmark_symbol or "QQQ")[:32],
                            timeframe="1d",
                            initial_capital=100000.0,
                            cash=100000.0,
                            current_equity=100000.0,
                            peak_equity=100000.0,
                            max_drawdown_pct=0.0,
                            max_allowed_dd_pct=18.0 if cand_mkt != "CRYPTO" else 22.0,
                            realistic_costs=True,
                            status="RUNNING",
                            guardian_state="HEALTHY",
                            guardian_reason_zh=rsn,
                            consecutive_elim_days=0,
                            last_elim_check_date=eff_date,
                            is_archived=False,
                        )
                        db.add(new_dep)
                        db.flush()
                        new_dep_id = int(new_dep.id)
                    cand_ver.lifecycle_status = "PAPER"

                active_vp_count += 1
                active_version_ids.add(int(cand_ver.id))
                active_entries.append(
                    {
                        "deployment_id": new_dep_id,
                        "version_id": cand_ver.id,
                        "template_id": cand_ver.template_id,
                        "name_zh": cand_ver.name_zh,
                        "returns": cand_rets,
                    }
                )
                promoted.append(
                    {
                        "deployment_id": new_dep_id,
                        "version_id": cand_ver.id,
                        "name_zh": cand_ver.name_zh,
                        "market_group": cand_mkt,
                        "max_abs_corr": max_corr,
                        "oos_sharpe": round(oos_sh, 3),
                    }
                )
                _add_audit(
                    event_type="AUTO_PROMOTE",
                    deployment_id=new_dep_id,
                    version_id=cand_ver.id,
                    market_group=cand_mkt,
                    strategy_name_zh=cand_ver.name_zh,
                    reason_zh=rsn,
                    metrics={
                        "max_abs_corr": max_corr,
                        "corr_threshold": eff_corr_limit,
                        "oos_sharpe": round(oos_sh, 3),
                        "active_after": active_vp_count,
                        "active_cap": eff_cap,
                    },
                )

        if not dry_run:
            db.commit()
    finally:
        db.close()

    prefix = "[演练] " if dry_run else ""
    if eliminated or promoted or cooldown_ticks or guardrail_blocks:
        summary_zh = (
            f"{prefix}影子赛马场无人值守守护完成（{eff_date}）："
            f"自动淘汰暂停 {len(eliminated)} 套 · 自动晋级补位 {len(promoted)} 套 · "
            f"冷静期观察 {len(cooldown_ticks)} 套 · 护栏拦截 {len(guardrail_blocks)} 次，"
            f"当前在跑影子盘 {active_vp_count}/{eff_cap} 套（严格隔离真实资金）。"
        )
    else:
        summary_zh = (
            f"{prefix}影子赛马场无人值守守护巡检完成（{eff_date}）："
            f"全部 {active_vp_count}/{eff_cap} 套在跑虚拟影子盘状态正常，未触发淘汰或补位动作。"
        )

    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "check_date": eff_date,
        "trigger_source": trigger_source,
        "active_virtual_paper_count": active_vp_count,
        "max_active_cap": eff_cap,
        "cooldown_days": eff_cooldown,
        "max_corr_threshold": eff_corr_limit,
        "eliminated_count": len(eliminated),
        "promoted_count": len(promoted),
        "cooldown_count": len(cooldown_ticks),
        "guardrail_blocked_count": len(guardrail_blocks),
        "eliminated": eliminated,
        "promoted": promoted,
        "cooldown_ticks": cooldown_ticks,
        "guardrail_blocks": guardrail_blocks,
        "events": recorded_events,
        "guardrails": dict(ARENA_GOVERNANCE_GUARDRAILS),
        "summary_plain_zh": summary_zh,
    }

