"""Milestone M3 (`v4.3.0`) Test Suite: Controlled RD-Agent Discovery, AST Sandbox & Sealed Holdout Vault.

Covers:
1. AST whitelist sandbox escape rejection (imports, dunder attributes, eval/open, lambdas,
   comprehensions, keyword args, negative lookahead lags `ts_delay(close, -1)`, zero/huge windows)
   + 0-leakage causality proof for every expression in `ECONOMIC_HYPOTHESIS_BANK`.
2. Immutable M1 threshold anti-tampering (`ThresholdTamperingError` / HTTP 400).
3. Sealed Holdout Vault 1-shot budget enforcement (`HOLDOUT_BUDGET_BLOCKED`), mandatory failed &
   sandbox-rejected trial archiving in `rd_hypotheses` & `strategy_experiments` (increasing `N`),
   HTTP 405 on `DELETE`, and `can_trade_live == False` hard invariant.
4. FastAPI `/api/strategy-lab/rd/*` endpoints, RBAC isolation, Daily Report Section 9 RD-Agent
   summary rendering (Markdown + Email HTML), and `worker.run_rd_discover` mode.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any, Dict, List

import numpy as np
import pytest
from fastapi.testclient import TestClient

from database import init_db
from main import app
from strategy_lab.ast_sandbox import (
    SandboxFactorStrategy,
    SandboxSecurityError,
    evaluate_sandbox_expression,
    validate_ast_expression,
)
from strategy_lab.rd_loop import (
    ECONOMIC_HYPOTHESIS_BANK,
    RD_STRATEGY_LEDGER_ID,
    ThresholdTamperingError,
    enforce_immutable_thresholds,
    evaluate_single_rd_expression,
    get_rd_agent_overview,
    run_controlled_rd_discovery,
)
from strategy_lab.registry import get_cumulative_trials
from strategy_lab.verifier import run_lookahead_and_stability_audit


def _make_bars(n: int = 560, *, seed: int = 101, drift: float = 0.0014, cyc_p: float = 20.0) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    price = 120.0
    start = datetime(2023, 1, 2)
    bars: List[Dict[str, Any]] = []
    for i in range(n):
        dt = start + timedelta(days=i)
        wave = 0.018 * math.sin(2.0 * math.pi * i / cyc_p)
        noise = float(rng.normal(0.0, 0.004))
        ret = drift + wave + noise
        op = price * (1.0 + 0.2 * noise)
        cl = max(10.0, price * (1.0 + ret))
        hi = max(op, cl) * (1.0 + abs(float(rng.normal(0.004, 0.0015))))
        lo = min(op, cl) * (1.0 - abs(float(rng.normal(0.004, 0.0015))))
        vol = 2_400_000.0 * (1.0 + 0.5 * abs(math.sin(i / 4.0)))
        bars.append(
            {
                "date": dt.strftime("%Y-%m-%d"),
                "time": dt.strftime("%Y-%m-%d"),
                "open": round(op, 4),
                "high": round(hi, 4),
                "low": round(lo, 4),
                "close": round(cl, 4),
                "volume": round(vol, 2),
                "is_closed": True,
            }
        )
        price = cl
    return bars


def test_ast_sandbox_blocks_escapes_injections_and_negative_lookahead():
    bars = _make_bars(160)

    malicious_or_leaky = [
        "__import__('os').system('id')",
        "close.__class__.__bases__[0].__subclasses__()",
        "eval('close + 1')",
        "open('/etc/passwd')",
        "close.shift(-1)",
        "close.rolling(5).mean()",
        "(lambda x: x)(close)",
        "[x for x in close]",
        "ts_delay(close, -3)",
        "ts_delta(close, -1)",
        "ts_mean(close, 0)",
        "ts_mean(close, 500)",
        "ts_delay(close, close)",
        "ts_mean(close, d=10)",
        "close[0]",
        "'string_literal'",
        "unknown_var + 1",
    ]
    for bad in malicious_or_leaky:
        with pytest.raises(SandboxSecurityError):
            evaluate_sandbox_expression(bad, bars)

    # Verify EVERY built-in economic hypothesis passes AST whitelist + 0-flip causality audit
    for hyp in ECONOMIC_HYPOTHESIS_BANK:
        validate_ast_expression(hyp["expression"])
        strat = SandboxFactorStrategy(
            expression=hyp["expression"],
            name=hyp["title_zh"],
            entry_z=hyp["entry_z"],
            exit_z=hyp["exit_z"],
            norm_window=hyp["norm_window"],
        )
        audit = run_lookahead_and_stability_audit(strat, bars, market="US", interval="1d")
        assert audit["lookahead_flips"] == 0, f"RD hypothesis leaked future data: {hyp['title_zh']} -> {audit}"
        assert audit["passed"] is True, f"RD hypothesis unstable warmup: {hyp['title_zh']} -> {audit}"

    # Flat-series zero-variance safety
    flat_bars = [
        {"date": f"2025-01-{(i % 28) + 1:02d}", "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 5000.0}
        for i in range(80)
    ]
    for hyp in ECONOMIC_HYPOTHESIS_BANK[:4]:
        s = evaluate_sandbox_expression(hyp["expression"], flat_bars)
        assert not np.isinf(s.to_numpy(dtype=np.float64)).any()


def test_threshold_tampering_blocked_and_stricter_allowed():
    # Relaxing any M1 frozen admission bar MUST raise ThresholdTamperingError
    for tamper in (
        {"min_oos_sharpe": 0.25},
        {"min_dsr_pct": 60.0},
        {"max_pbo": 0.65},
        {"min_stress_2x_return_pct": -2.0},
        {"max_lookahead_flips": 1},
        {"min_oos_trades_1d": 5},
        {"min_shadow_days": 3},
        {"min_shadow_trades": 2},
    ):
        with pytest.raises(ThresholdTamperingError):
            enforce_immutable_thresholds(tamper)

    # Tightening thresholds strictly IS permitted
    stricter = enforce_immutable_thresholds({"min_oos_sharpe": 0.85, "max_pbo": 0.25})
    assert stricter["min_oos_sharpe"] == 0.85
    assert stricter["max_pbo"] == 0.25


def test_sealed_holdout_budget_and_mandatory_failed_trial_archiving():
    init_db()
    bars = _make_bars(560, seed=202, drift=0.0014, cyc_p=18.0)
    trials_before = get_cumulative_trials(RD_STRATEGY_LEDGER_ID)

    # Submit 3 hypotheses including 1 malicious AST escape + 2 strong cyclical expressions,
    # deliberately attempting holdout_budget=5 (engine MUST clamp budget to 1!)
    res = run_controlled_rd_discovery(
        symbol="QQQ",
        bars=bars,
        max_iterations=3,
        holdout_budget=5,
        custom_hypotheses=[
            {
                "title_zh": "恶意越权尝试（应被 AST 沙箱拦截并永久记账）",
                "economic_rationale": "安全红队测试",
                "expression": "__import__('os').popen('whoami').read()",
                "entry_z": 0.5,
                "exit_z": -0.1,
            },
            {
                "title_zh": "超卖反转假设 A",
                "economic_rationale": "周期超卖均值回归",
                "expression": "safe_div(50.0 - rsi(close, 8), 20.0)",
                "entry_z": 0.55,
                "exit_z": -0.20,
                "norm_window": 18,
            },
            {
                "title_zh": "超卖反转假设 B",
                "economic_rationale": "周期超卖与短均偏离回归",
                "expression": "safe_div(50.0 - rsi(close, 10), 20.0) + 0.2 * safe_div(vwap - close, atr(14) + 1e-6)",
                "entry_z": 0.55,
                "exit_z": -0.20,
                "norm_window": 18,
            },
        ],
    )
    sess = res["session"]
    hyps = res["hypotheses"]

    assert sess["holdout_budget"] == 1  # Hard clamped to 1!
    assert sess["holdout_unlocks_used"] <= 1
    assert sess["candidates_generated"] == 3
    assert sess["candidates_sandbox_rejected"] == 1
    assert len(hyps) == 3

    # 1) Malicious candidate was blocked AND permanently archived
    assert hyps[0]["sandbox_passed"] is False
    assert hyps[0]["verdict"] == "SANDBOX_REJECTED"
    assert hyps[0]["experiment_uid"] is not None

    # 2) At most 1 candidate unlocked Sealed Holdout; if both valid candidates passed Dev, the 2nd MUST be budget-blocked
    unlocked = [h for h in hyps if h["holdout_unlocked"]]
    assert len(unlocked) <= 1
    dev_passed_list = [h for h in hyps if h["dev_passed"]]
    if len(dev_passed_list) >= 2:
        assert any(h["verdict"] == "HOLDOUT_BUDGET_BLOCKED" for h in dev_passed_list)

    # 3) Cumulative N_trials in strategy_experiments strictly increased for ALL searched hypotheses
    trials_after = get_cumulative_trials(RD_STRATEGY_LEDGER_ID)
    assert trials_after > trials_before

    # 4) AI can NEVER unlock live capital
    for h in hyps:
        assert h["can_trade_live"] is False
        assert h["lifecycle_cap"] != "APPROVED_LIVE"

    # 5) Overview reflects archived sessions & hypotheses
    ov = get_rd_agent_overview()
    assert ov["append_only"] is True
    assert ov["counts"]["total_sessions"] >= 1
    assert ov["counts"]["total_hypotheses"] >= 3
    assert ov["counts"]["sandbox_rejected"] >= 1


def test_rd_agent_fastapi_endpoints_rbac_405_daily_report_and_worker(monkeypatch):
    init_db()
    bars = _make_bars(520, seed=303)

    from api import strategy_lab as sl_api

    monkeypatch.setattr(sl_api.gateway, "get_historical_bars", lambda sym, period="2y", **kw: bars)
    client = TestClient(app)

    # 1) Public read endpoints
    r_spec = client.get("/api/strategy-lab/rd/sandbox-spec")
    assert r_spec.status_code == 200
    assert "ts_delay" in [f["name"] for f in r_spec.json()["sandbox"]["allowed_functions"]]

    r_ov = client.get("/api/strategy-lab/rd/overview")
    assert r_ov.status_code == 200
    assert r_ov.json()["append_only"] is True

    # 2) Threshold tampering via API returns HTTP 400 THRESHOLD_TAMPERING_BLOCKED
    r_tamper = client.post(
        "/api/strategy-lab/rd/run",
        json={"symbol": "QQQ", "max_iterations": 2, "custom_thresholds": {"min_oos_sharpe": 0.1}},
    )
    assert r_tamper.status_code == 400
    assert r_tamper.json()["detail"]["code"] == "THRESHOLD_TAMPERING_BLOCKED"

    # 3) Custom causal expression evaluation via API
    r_expr = client.post(
        "/api/strategy-lab/rd/evaluate-expression",
        json={
            "symbol": "QQQ",
            "expression": "ts_decay_linear(clv, 5) + 0.25 * safe_div(ts_delta(close, 15), atr(15) + 1e-6)",
            "title_zh": "API 沙箱自定义验证",
            "unlock_holdout": False,
        },
    )
    assert r_expr.status_code == 200
    body_expr = r_expr.json()
    assert body_expr["hypotheses"][0]["sandbox_passed"] is True
    assert body_expr["hypotheses"][0]["holdout_unlocked"] is False

    # 4) Physical deletion of sessions / hypotheses returns HTTP 405 APPEND_ONLY_LEDGER
    sess_id = body_expr["session"]["id"]
    hyp_id = body_expr["hypotheses"][0]["id"]
    assert client.delete(f"/api/strategy-lab/rd/sessions/{sess_id}").status_code == 405
    assert client.delete(f"/api/strategy-lab/rd/hypotheses/{hyp_id}").status_code == 405

    # 5) RBAC enforcement on POST /rd/run when INTERNAL_SERVICE_SECRET is enabled
    import security.service_auth as sa_mod

    monkeypatch.setattr(sa_mod.settings, "INTERNAL_SERVICE_SECRET", "v43-rd-secret")
    assert client.post("/api/strategy-lab/rd/run", json={"symbol": "QQQ", "max_iterations": 2}).status_code == 401
    assert (
        client.post(
            "/api/strategy-lab/rd/run",
            json={"symbol": "QQQ", "max_iterations": 2},
            headers={"X-QuantPilot-Service-Secret": "v43-rd-secret", "X-QuantPilot-User-Role": "public"},
        ).status_code
        == 403
    )
    r_admin = client.post(
        "/api/strategy-lab/rd/run",
        json={"symbol": "QQQ", "max_iterations": 2, "holdout_budget": 1},
        headers={"X-QuantPilot-Service-Secret": "v43-rd-secret", "X-QuantPilot-User-Role": "admin"},
    )
    assert r_admin.status_code == 200
    assert r_admin.json()["session"]["candidates_generated"] == 2
    assert r_admin.json()["governance_guarantees"]["live_trading_blocked_for_ai"] is True

    # 6) Daily Research Report & Mobile Email HTML surface RD-Agent findings in Section 9
    from datetime import timezone
    from decision.daily_report import generate_daily_report
    from decision.report_email import render_daily_report_html

    monkeypatch.setattr(
        "decision.daily_report.gateway.get_quote",
        lambda sym, **kw: {
            "symbol": sym,
            "price": 450.0,
            "change_percent": 0.65,
            "quality_status": "REALTIME",
            "source": "mock",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    rep_full = generate_daily_report(universe=["QQQ"], markets=["US"], persist=False)
    rd_sum = rep_full["report"]["strategy_status"]["governance"]["rd_agent_summary"]
    assert rd_sum["total_hypotheses"] >= 3
    md_txt = rep_full["markdown"]
    html_txt = render_daily_report_html(rep_full["report"])
    assert "RD-Agent 自动研发累计假设" in md_txt
    assert "RD-Agent 自动研发累计假设" in html_txt

    # 7) Standalone worker `--mode rd-discover` smoke check
    import worker as worker_mod

    monkeypatch.setattr(worker_mod.gateway, "get_historical_bars", lambda sym, period="2y", **kw: bars)
    w_res = worker_mod.run_rd_discover(symbols=["QQQ"], max_iterations=2, force_lease=True)
    assert w_res["skipped"] is False
    assert w_res["sessions_completed"] == 1
