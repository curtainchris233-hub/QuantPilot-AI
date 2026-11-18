"""Signal Bus, Lifecycle State Machine, Audit Trail & Daily Research Brief.

Implements PRD V2.1 §3.7:
- Three-tier signal hierarchy (L1 Risk Exit / L2 Actionable Opportunity / L3 Watchlist)
- Deduplication: identical active (pending/confirmed) signal is updated in place rather than duplicated
- Lifecycle transitions: pending -> confirmed -> executed -> reviewed (or dismissed)
- Full audit logging in `signal_audit_log`
- Daily Research Brief generator grounded in live market indices and active signals
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from app.db import db, utc_now_iso
from app.models.schemas import SignalStatus, StockScoreResponse
from app.services.market_data import market_gateway
from app.services.scoring_engine import scoring_engine

logger = logging.getLogger(__name__)

VALID_TRANSITIONS: Dict[str, set[str]] = {
    "pending": {"confirmed", "dismissed"},
    "confirmed": {"executed", "dismissed"},
    "executed": {"reviewed"},
    "reviewed": set(),
    "dismissed": {"pending"},
}


def _row_to_signal_dict(row: Dict[str, Any]) -> Dict[str, Any]:
    plan = None
    if row.get("trade_plan_json"):
        try:
            plan = json.loads(row["trade_plan_json"])
        except Exception:
            plan = None
    audit_rows = db.fetchall(
        "SELECT id, prev_status, new_status, actor, comment, created_at FROM signal_audit_log WHERE signal_id = ? ORDER BY id ASC",
        (row["id"],),
    )
    return {
        "id": row["id"],
        "symbol": row["symbol"],
        "market": row["market"],
        "signal_level": row["signal_level"],
        "title": row["title"],
        "decision_label": row["decision_label"],
        "status": row["status"],
        "investment_score": row["investment_score"],
        "timing_score": row["timing_score"],
        "risk_score": row["risk_score"],
        "trade_plan": plan,
        "trigger_reason": row["trigger_reason"],
        "notes": row.get("notes") or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "confirmed_at": row.get("confirmed_at"),
        "executed_at": row.get("executed_at"),
        "reviewed_at": row.get("reviewed_at"),
        "audit_trail": audit_rows,
    }


class SignalOrchestrationService:
    """Orchestrates signal generation from 3D scores, deduplication, and execution review."""

    def upsert_signal_from_score(self, score_resp: StockScoreResponse) -> Dict[str, Any]:
        canonical = score_resp.canonical_symbol
        lvl = score_resp.signal_level
        dedup_key = f"{canonical}:{lvl}:{score_resp.matched_rule}"
        now = utc_now_iso()

        title_prefix = {
            "L1": f"🔴 [L1 风险退出] {canonical}",
            "L2": f"🟢 [L2 正式机会] {canonical}",
            "L3": f"🟡 [L3 观察跟踪] {canonical}",
        }[lvl]
        title = f"{title_prefix} · {score_resp.decision_label}"
        plan_json = json.dumps(score_resp.trade_plan.model_dump(), ensure_ascii=False) if score_resp.trade_plan else None

        existing = db.fetchone(
            """
            SELECT * FROM signals
            WHERE dedup_key = ? AND status IN ('pending', 'confirmed')
            ORDER BY id DESC LIMIT 1
            """,
            (dedup_key,),
        )

        if existing:
            db.execute(
                """
                UPDATE signals
                SET investment_score = ?, timing_score = ?, risk_score = ?,
                    trade_plan_json = ?, trigger_reason = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    score_resp.investment.total_score,
                    score_resp.timing.total_score,
                    score_resp.risk.total_score,
                    plan_json,
                    score_resp.matched_rule,
                    now,
                    existing["id"],
                ),
            )
            refreshed = db.fetchone("SELECT * FROM signals WHERE id = ?", (existing["id"],))
            assert refreshed is not None
            return {**_row_to_signal_dict(refreshed), "deduplicated": True}

        db.execute(
            """
            INSERT INTO signals
            (symbol, market, signal_level, title, decision_label, status,
             investment_score, timing_score, risk_score, trade_plan_json,
             trigger_reason, dedup_key, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, '', ?, ?)
            """,
            (
                canonical,
                score_resp.market,
                lvl,
                title,
                score_resp.decision_label,
                score_resp.investment.total_score,
                score_resp.timing.total_score,
                score_resp.risk.total_score,
                plan_json,
                score_resp.matched_rule,
                dedup_key,
                now,
                now,
            ),
        )
        created = db.fetchone("SELECT * FROM signals WHERE dedup_key = ? ORDER BY id DESC LIMIT 1", (dedup_key,))
        assert created is not None
        db.execute(
            """
            INSERT INTO signal_audit_log (signal_id, prev_status, new_status, actor, comment, created_at)
            VALUES (?, 'none', 'pending', 'orchestrator', ?, ?)
            """,
            (created["id"], f"Decision Matrix triggered: {score_resp.matched_rule}", now),
        )
        return {**_row_to_signal_dict(created), "deduplicated": False}

    def scan_watchlist_and_generate_signals(self, symbols: Optional[List[str]] = None) -> Dict[str, Any]:
        if symbols:
            target_symbols = symbols
        else:
            rows = db.fetchall("SELECT symbol FROM watchlist ORDER BY added_at ASC")
            target_symbols = [r["symbol"] for r in rows]

        generated: List[Dict[str, Any]] = []
        errors: List[Dict[str, str]] = []
        for sym in target_symbols:
            try:
                sc = scoring_engine.score_stock(sym)
                sig = self.upsert_signal_from_score(sc)
                generated.append(sig)
            except Exception as exc:
                errors.append({"symbol": sym, "error": str(exc)})

        return {
            "scanned_count": len(target_symbols),
            "signals_processed": len(generated),
            "signals": generated,
            "errors": errors,
        }

    def list_signals(
        self,
        level: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        clauses = ["1=1"]
        params: List[Any] = []
        if level and level in ("L1", "L2", "L3"):
            clauses.append("signal_level = ?")
            params.append(level)
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        params.append(max(1, min(limit, 300)))
        sql = f"SELECT * FROM signals WHERE {' AND '.join(clauses)} ORDER BY CASE signal_level WHEN 'L1' THEN 1 WHEN 'L2' THEN 2 ELSE 3 END, updated_at DESC LIMIT ?"
        rows = db.fetchall(sql, tuple(params))
        return [_row_to_signal_dict(r) for r in rows]

    def transition_signal_status(
        self,
        signal_id: int,
        new_status: SignalStatus,
        actor: str = "operator",
        comment: str = "",
    ) -> Dict[str, Any]:
        row = db.fetchone("SELECT * FROM signals WHERE id = ?", (signal_id,))
        if not row:
            raise KeyError(f"Signal #{signal_id} not found")
        prev_status = row["status"]
        if prev_status == new_status:
            return _row_to_signal_dict(row)
        allowed = VALID_TRANSITIONS.get(prev_status, set())
        if new_status not in allowed:
            raise ValueError(
                f"非法状态流转: {prev_status} -> {new_status}（允许的目标状态: {sorted(allowed) or '终态不可变更'}）"
            )

        now = utc_now_iso()
        ts_col = {
            "confirmed": "confirmed_at",
            "executed": "executed_at",
            "reviewed": "reviewed_at",
        }.get(new_status)

        if ts_col:
            db.execute(
                f"UPDATE signals SET status = ?, notes = CASE WHEN ? != '' THEN ? ELSE notes END, updated_at = ?, {ts_col} = ? WHERE id = ?",
                (new_status, comment, comment, now, now, signal_id),
            )
        else:
            db.execute(
                "UPDATE signals SET status = ?, notes = CASE WHEN ? != '' THEN ? ELSE notes END, updated_at = ? WHERE id = ?",
                (new_status, comment, comment, now, signal_id),
            )

        db.execute(
            """
            INSERT INTO signal_audit_log (signal_id, prev_status, new_status, actor, comment, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (signal_id, prev_status, new_status, actor, comment or f"Transitioned to {new_status}", now),
        )
        updated = db.fetchone("SELECT * FROM signals WHERE id = ?", (signal_id,))
        assert updated is not None
        return _row_to_signal_dict(updated)

    def generate_daily_brief(self) -> Dict[str, Any]:
        indices = ["SPY", "QQQ", "^VIX", "0700.HK", "600519.SH"]
        market_overview: List[Dict[str, Any]] = []
        for sym in indices:
            try:
                q = market_gateway.get_quote(sym)
                market_overview.append(
                    {
                        "symbol": sym,
                        "name": q.name,
                        "price": q.price,
                        "change_pct": q.change_pct,
                        "source": q.provenance.source,
                        "quality_status": q.provenance.quality_status,
                    }
                )
            except Exception as exc:
                market_overview.append(
                    {
                        "symbol": sym,
                        "name": sym,
                        "price": None,
                        "change_pct": None,
                        "source": "unavailable",
                        "quality_status": "unavailable",
                        "error": str(exc),
                    }
                )

        all_active = self.list_signals(limit=100)
        l1_list = [s for s in all_active if s["signal_level"] == "L1" and s["status"] != "dismissed"]
        l2_list = [s for s in all_active if s["signal_level"] == "L2" and s["status"] != "dismissed"]
        l3_list = [s for s in all_active if s["signal_level"] == "L3" and s["status"] != "dismissed"]

        todos: List[str] = []
        for s in l1_list[:3]:
            todos.append(f"优先核查 {s['symbol']} 的 L1 风险退出信号 ({s['trigger_reason']})")
        for s in l2_list[:3]:
            if s["status"] == "pending":
                todos.append(f"审阅并确认 {s['symbol']} 的 L2 交易计划（R:R 达标校验）")
            elif s["status"] == "confirmed":
                todos.append(f"跟踪 {s['symbol']} 入场触发条件并记录模拟执行")
        if not todos:
            todos.append("当前无紧急 L1/L2 待确认指令，建议在 Screener 刷新核心候选池评分")

        return {
            "generated_at": utc_now_iso(),
            "schedule_rule": "08:00 BJT (US Market Post-Close Cadence)",
            "market_overview": market_overview,
            "counts": {
                "L1_risk_exit": len(l1_list),
                "L2_opportunities": len(l2_list),
                "L3_observations": len(l3_list),
            },
            "l1_signals": l1_list[:5],
            "l2_signals": l2_list[:5],
            "l3_signals": l3_list[:8],
            "action_items": todos,
        }


signal_service = SignalOrchestrationService()
