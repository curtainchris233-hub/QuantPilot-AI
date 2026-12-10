"""Tests for QuantPilot AI v5.3 / Phase 4: Unified Deployments, Formal Signal Ledger,
Independent Multi-Symbol Virtual Accounts, Guardian, Position Ownership Guard & Daily Report."""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from typing import Any, Dict, List
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import database
from engine.dsl_compiler import compile_strategy_dsl
from engine.evidence_provenance import build_strategy_evidence_envelope
from engine.factors import record_research_trial
from engine.risk_overlay import RiskOverlayConfig
from main import app
from models.trading import BrokerAccount, ExecutionOrder, RiskPolicy, StrategyPosition
from trading.execution_service import create_broker_account, submit_order_intent, update_risk_policy


def _make_bars(
    *,
    n: int = 85,
    start_price: float = 100.0,
    drift: float = 0.002,
    amp: float = 0.012,
    phase: float = 0.0,
) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    cur = date(2025, 1, 2)
    px = float(start_price)
    i = 0
    while len(bars) < n:
        if cur.weekday() < 5:
            ret = drift + math.sin(i * 0.25 + phase) * amp * 0.4
            o = px * (1.0 + math.cos(i * 0.3 + phase) * 0.002)
            c = max(2.0, o * (1.0 + ret))
            hi = max(o, c) * 1.008
            lo = min(o, c) * 0.992
            bars.append(
                {
                    "date": cur.isoformat(),
                    "open": round(o, 4),
                    "high": round(hi, 4),
                    "low": round(lo, 4),
                    "close": round(c, 4),
                    "volume": 6_000_000.0,
                }
            )
            px = c
            i += 1
        cur += timedelta(days=1)
    return bars


SAMPLE_ROTATION_DSL = json.dumps(
    {
        "name_zh": "V53测试周频轮动",
        "universe": "group:02｜半导体与存储",
        "rebalance": "weekly",
        "top_n": 2,
        "weight_scheme": "equal",
        "filter": "close > 0",
        "order_by": "rank(ret_5d)",
    },
    ensure_ascii=False,
)


def _seed_pass_evidence() -> str:
    oos = {
        "total_return_pct": 18.4,
        "sharpe_ratio": 1.25,
        "max_drawdown_pct": 9.2,
        "trade_count": 42,
        "dsr_pct": 95.0,
        "pbo": 0.21,
        "stress_2x_return_pct": 4.6,
        "lookahead_flips": 0,
    }
    holdout = {
        "total_return_pct": 7.6,
        "sharpe_ratio": 1.05,
        "max_drawdown_pct": 5.4,
        "trade_count": 22,
    }
    compiled = compile_strategy_dsl(SAMPLE_ROTATION_DSL)
    dataset_scope_fingerprint = f"scope-{compiled.code_hash[:26]}"
    evidence_config = {
        "config_version": 1,
        "initial_capital": 100000.0,
        "interval": "1d",
    }
    envelope = build_strategy_evidence_envelope(
        kind="dsl_cross_section",
        code_hash=compiled.code_hash,
        params={},
        interval="1d",
        oos_metrics=oos,
        holdout_metrics=holdout,
        full_metrics=oos,
        dataset_scope_fingerprint=dataset_scope_fingerprint,
        dataset_content_fingerprint="c" * 64,
        data_source="SERVER_MARKET_DATA",
        data_as_of="2026-01-30",
        evidence_config=evidence_config,
        execution_config={
            "config_version": 1,
            "kind": "dsl_cross_section",
            "interval": "1d",
            "initial_capital": 100000.0,
            "max_single_weight": 0.35,
            "stop_loss_pct": None,
            "realistic_costs": True,
            "cost_multiplier": 1.0,
            "warmup_bars": 30,
            "rebalance": "weekly",
            "top_n": 2,
            "weight_scheme": "equal",
            "risk_overlay": RiskOverlayConfig().to_dict(),
            "benchmark_symbol": "QQQ",
        },
        universe_symbols=["NVDA", "AVGO", "AMD"],
    )
    trial = record_research_trial(
        run_kind="EVOLUTION_SEARCH",
        name_zh="V53 服务端准入证据",
        kind="dsl_cross_section",
        code_hash=compiled.code_hash,
        universe_ref="group:02｜半导体与存储",
        dataset_fingerprint=dataset_scope_fingerprint,
        holdout_window_key=f"v53-formal-evidence|{uuid4()}",
        holdout_unsealed=True,
        status="SUCCEEDED",
        metrics=envelope,
    )
    assert trial["experiment_uid"], trial
    return str(trial["experiment_uid"])


def test_c12_eligibility_gate_and_c08_replay_idempotency_and_virtual_ledger():
    client = TestClient(app)

    # 1. Freeze a WARN version -> FORMAL_NOTIFY must be rejected (C12)
    r_warn_ver = client.post(
        "/api/engine/versions",
        json={
            "kind": "dsl_cross_section",
            "name_zh": "未达标候选策略",
            "source_code": SAMPLE_ROTATION_DSL,
            "verdict": "WARN",
            "verdict_summary_zh": "样本外稳定性一般",
        },
    )
    assert r_warn_ver.status_code == 200, r_warn_ver.text
    warn_ver_id = r_warn_ver.json()["id"]

    r_reject_formal = client.post(
        "/api/engine/deployments",
        json={"version_id": warn_ver_id, "mode": "FORMAL_NOTIFY"},
    )
    assert r_reject_formal.status_code == 400
    assert "PASS" in r_reject_formal.text

    # Deploying WARN version as VIRTUAL_PAPER is allowed, but classification MUST be RESEARCH_OBSERVE (never FORMAL!)
    r_warn_dep = client.post(
        "/api/engine/deployments",
        json={"version_id": warn_ver_id, "mode": "VIRTUAL_PAPER", "initial_capital": 100000.0},
    )
    assert r_warn_dep.status_code == 200
    assert r_warn_dep.json()["classification"] == "RESEARCH_OBSERVE"

    # 2. Freeze a PASS version -> FORMAL / VIRTUAL_PAPER produces FORMAL signals
    r_pass_ver = client.post(
        "/api/engine/versions",
        json={
            "kind": "dsl_cross_section",
            "name_zh": "通过盲测半导体轮动",
            "source_code": SAMPLE_ROTATION_DSL,
            # PASS 只能由服务端研究台账中的运行记录重算。
            "evidence_run_id": _seed_pass_evidence(),
        },
    )
    assert r_pass_ver.status_code == 200
    pass_ver_id = r_pass_ver.json()["id"]

    r_dep = client.post(
        "/api/engine/deployments",
        json={
            "version_id": pass_ver_id,
            "name_zh": "半导体轮动虚拟盘",
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
            "max_allowed_dd_pct": 20.0,
        },
    )
    assert r_dep.status_code == 200, r_dep.text
    dep_id = r_dep.json()["id"]
    assert r_dep.json()["classification"] == "FORMAL"

    bars_map = {
        "NVDA": _make_bars(n=85, start_price=100.0, drift=0.0035, phase=0.1),
        "AVGO": _make_bars(n=85, start_price=140.0, drift=0.0025, phase=1.2),
        "AMD": _make_bars(n=85, start_price=120.0, drift=-0.0005, phase=2.4),
    }

    # Step across 30 bars so signals trigger, virtual NEXT_OPEN orders fill, and 20D posterior outcomes mature
    r_step1 = client.post(
        f"/api/engine/deployments/{dep_id}/step",
        json={"bars_by_symbol": bars_map, "lookback_bars": 30},
    )
    assert r_step1.status_code == 200, r_step1.text
    step1 = r_step1.json()
    assert step1["processed_bars"] == 30
    assert step1["new_signals_count"] >= 2
    assert step1["filled_virtual_orders"] >= 2
    assert step1["classification"] == "RESEARCH_OBSERVE"
    assert step1["data_source"] == "CLIENT_OVERRIDE"

    # 3. C08 Replay Idempotency: re-running step 15 times on identical bars emits ZERO duplicates!
    for _ in range(15):
        r_rep = client.post(
            f"/api/engine/deployments/{dep_id}/step",
            json={"bars_by_symbol": bars_map, "lookback_bars": 30},
        )
        assert r_rep.status_code == 200
        rep_json = r_rep.json()
        assert rep_json["already_up_to_date"] is True
        assert rep_json["new_signals_count"] == 0
        assert rep_json["filled_virtual_orders"] == 0

    # 4. Inspect Virtual Account conservation, 5-part card, and posterior 20D outcomes
    r_va = client.get(f"/api/engine/deployments/{dep_id}/virtual-account")
    assert r_va.status_code == 200
    va = r_va.json()
    assert len(va["equity_curve"]) == 30
    last_val = va["equity_curve"][-1]
    assert math.isclose(
        last_val["equity"],
        last_val["cash"] + last_val["holdings_value"],
        abs_tol=0.05,
    )
    assert any(o["status"] == "FILLED" and o["slippage_bps"] is not None for o in va["orders"])

    # Verify Formal Signal Ledger & 5-part plain-Chinese detail
    r_sigs = client.get("/api/engine/formal-signals", params={"deployment_id": dep_id})
    assert r_sigs.status_code == 200
    sigs_data = r_sigs.json()
    assert sigs_data["count"] >= 2
    assert all(s["classification"] == "RESEARCH_OBSERVE" for s in sigs_data["items"])
    assert all(s["data_quality"] == "CLIENT_OVERRIDE" for s in sigs_data["items"])
    first_sig = sigs_data["items"][0]
    # 新信号必须记录组合构造口径（模型版本、上限、是否回补），页面文案要写明
    from quant_core.portfolio import NORMALIZATION_MODEL

    assert first_sig["construction"]["model"] == NORMALIZATION_MODEL
    assert first_sig["construction"]["max_symbol_weight_pct"] > 0
    assert first_sig["construction"]["redistributes_excess"] is False
    assert "组合构造" in first_sig["detail_5part"]["why_triggered_zh"]
    for part_key in (
        "why_triggered_zh",
        "reliability_zh",
        "how_to_observe_zh",
        "account_plan_zh",
        "posterior_outcome_zh",
    ):
        assert first_sig["detail_5part"].get(part_key), f"Missing 5-part key: {part_key}"
    # Earliest signals from 25+ trading days ago must have 20D posterior outcomes evaluated!
    assert any(s["outcome_status"] == "EVALUATED" and s["ret_20d_pct"] is not None for s in sigs_data["items"])

    # 5. C09 Data Freshness / Stale Block
    r_stale = client.post(
        f"/api/engine/deployments/{dep_id}/step",
        json={
            "bars_by_symbol": bars_map,
            "enforce_freshness": True,
            "max_stale_days": 5,
            "as_of_today": "2026-12-01",
        },
    )
    assert r_stale.status_code == 200
    assert r_stale.json()["data_blocked"] is True
    assert r_stale.json()["deployment"]["status"] == "DATA_BLOCKED"

    # Cleanup test deployments & versions (archive)
    client.patch(f"/api/engine/deployments/{dep_id}", json={"is_archived": True})
    client.patch(f"/api/engine/deployments/{r_warn_dep.json()['id']}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{pass_ver_id}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{warn_ver_id}", json={"is_archived": True})


def test_guardian_auto_pause_on_drawdown_breach():
    client = TestClient(app)

    r_ver = client.post(
        "/api/engine/versions",
        json={
            "kind": "dsl_cross_section",
            "name_zh": "回撤守护测试策略",
            "source_code": SAMPLE_ROTATION_DSL,
            "verdict": "PASS",
        },
    )
    ver_id = r_ver.json()["id"]

    # Tight 4% max_allowed_dd_pct on a sharply falling synthetic series
    r_dep = client.post(
        "/api/engine/deployments",
        json={
            "version_id": ver_id,
            "name_zh": "回撤熔断虚拟盘",
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
            "max_allowed_dd_pct": 4.0,
        },
    )
    dep_id = r_dep.json()["id"]

    crashing_bars = {
        "NVDA": _make_bars(n=55, start_price=150.0, drift=-0.015, amp=0.004),
        "AMD": _make_bars(n=55, start_price=120.0, drift=-0.018, amp=0.004),
    }
    r_step = client.post(
        f"/api/engine/deployments/{dep_id}/step",
        json={"bars_by_symbol": crashing_bars, "lookback_bars": 20},
    )
    assert r_step.status_code == 200
    dep_after = r_step.json()["deployment"]
    assert dep_after["max_drawdown_pct"] >= 4.0
    assert dep_after["guardian_state"] == "PAUSED_BY_GUARDIAN"
    assert dep_after["status"] == "PAUSED"

    # Paused deployments continue evaluating closed bars so risk-reducing exits are never hidden.
    r_continue = client.post(
        f"/api/engine/deployments/{dep_id}/step",
        json={"bars_by_symbol": crashing_bars, "lookback_bars": 5},
    )
    assert r_continue.status_code == 200
    assert r_continue.json().get("skipped_paused") is not True
    assert r_continue.json()["already_up_to_date"] is True

    client.patch(f"/api/engine/deployments/{dep_id}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{ver_id}", json={"is_archived": True})


def test_per_strategy_position_ownership_protects_manual_and_sibling_holdings(monkeypatch):
    price_book = {"AVGO": 100.0}
    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": price_book.get(sym.upper(), 100.0),
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    client = TestClient(app)
    accts = client.get("/api/trading/accounts").json()["accounts"]
    paper_acct = next(a for a in accts if a["broker"] == "local_paper")
    acct_id = paper_acct["id"]
    test_sym = "AVGO"

    # Clean any prior AVGO rows on local_paper before starting
    db = database.SessionLocal()
    try:
        db.query(StrategyPosition).filter(
            StrategyPosition.account_id == acct_id, StrategyPosition.symbol == test_sym
        ).delete()
        db.query(ExecutionOrder).filter(
            ExecutionOrder.account_id == acct_id, ExecutionOrder.symbol == test_sym
        ).delete()
        db.commit()
    finally:
        db.close()

    from trading.execution_service import set_kill_switch

    set_kill_switch(active=False, reason="test reset", cancel_open_orders=False)
    update_risk_policy(
        {
            "execution_mode": "READ_ONLY_PAPER",
            "kill_switch_active": False,
            "require_stop_loss": False,
            "max_position_pct": 40.0,
            "max_daily_orders": 50,
        }
    )

    try:
        # 1. Human manually buys 10 shares of AVGO (no strategy_id -> recorded as "manual")
        m_buy = submit_order_intent(
            {
                "account_id": acct_id,
                "symbol": test_sym,
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 10,
                "limit_price": 100.0,
                "reference_price": 100.0,
                "enforce_trade_laws": False,
            }
        )
        assert m_buy["order"]["status"] == "FILLED"

        # 2. Strategy A ("strat_alpha") buys 6 shares of AVGO
        price_book["AVGO"] = 101.8
        a_buy = submit_order_intent(
            {
                "account_id": acct_id,
                "symbol": test_sym,
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 6,
                "limit_price": 102.0,
                "reference_price": 101.8,
                "strategy_id": "strat_alpha",
                "enforce_trade_laws": False,
            }
        )
        assert a_buy["order"]["status"] == "FILLED"

        # 3. Strategy B ("strat_beta", owns 0 AVGO) tries to SELL 3 AVGO -> HARD REJECTED!
        price_book["AVGO"] = 105.0
        b_sell_attempt = submit_order_intent(
            {
                "account_id": acct_id,
                "symbol": test_sym,
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 3,
                "limit_price": 105.0,
                "reference_price": 105.0,
                "strategy_id": "strat_beta",
                "enforce_trade_laws": False,
            }
        )
        assert b_sell_attempt["order"]["status"] == "RISK_REJECTED"
        assert b_sell_attempt["risk_evaluation"]["code"] == "STRATEGY_POSITION_OWNERSHIP_EXCEEDED"
        assert b_sell_attempt["risk_evaluation"]["manual_protected_qty"] == pytest.approx(10.0)

        # 4. Strategy A tries to SELL 10 AVGO (owns only 6, eating 4 from manual!) -> HARD REJECTED!
        a_oversell = submit_order_intent(
            {
                "account_id": acct_id,
                "symbol": test_sym,
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 10,
                "limit_price": 105.0,
                "reference_price": 105.0,
                "strategy_id": "strat_alpha",
                "enforce_trade_laws": False,
            }
        )
        assert a_oversell["order"]["status"] == "RISK_REJECTED"
        assert a_oversell["risk_evaluation"]["code"] == "STRATEGY_POSITION_OWNERSHIP_EXCEEDED"

        # 5. Strategy A sells 4 AVGO (within its 6 owned shares) -> ALLOWED & FILLED!
        price_book["AVGO"] = 106.0
        a_valid_sell = submit_order_intent(
            {
                "account_id": acct_id,
                "symbol": test_sym,
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 4,
                "limit_price": 106.0,
                "reference_price": 106.2,
                "strategy_id": "strat_alpha",
                "enforce_trade_laws": False,
            }
        )
        assert a_valid_sell["order"]["status"] == "FILLED"

        # 6. Verify Deviation & Ownership Audit endpoint reports exact manual=10, strat_alpha=2 & bps slippage
        r_aud = client.get("/api/engine/deployments/deviation-audit", params={"account_id": acct_id})
        assert r_aud.status_code == 200
        aud = r_aud.json()
        own_map = {row["strategy_id"]: row["quantity"] for row in aud["position_ownership"] if row["symbol"] == test_sym}
        assert own_map["manual"] == pytest.approx(10.0)
        assert own_map["strat_alpha"] == pytest.approx(2.0)
        assert any(s["strategy_id"] == "strat_alpha" for s in aud["oms_strategy_slippage"])
    finally:
        db = database.SessionLocal()
        try:
            db.query(StrategyPosition).filter(
                StrategyPosition.account_id == acct_id, StrategyPosition.symbol == test_sym
            ).delete()
            db.query(ExecutionOrder).filter(
                ExecutionOrder.account_id == acct_id, ExecutionOrder.symbol == test_sym
            ).delete()
            db.commit()
        finally:
            db.close()
