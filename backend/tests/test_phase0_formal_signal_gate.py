"""Phase 0 回归：正式信号准入必须由服务端证据决定（fail-closed）。

修复前的漏洞（审计员已复现）：
- `POST /api/engine/versions` 直接采用请求体里的 `verdict`，并把 lifecycle 硬编码为 VALIDATED；
- `POST /api/engine/deployments` 只看这个客户端可写的 verdict；
于是 "verdict=PASS + 零指标" 就能创建 FORMAL_NOTIFY 部署并产出 classification=FORMAL 的信号。

本测试锁定新契约：
1. 客户端 verdict 被忽略，服务端按指标重算；证据不足 → WARN + DRAFT。
2. 只有证据完整且达标才 PASS + VALIDATED + 允许 FORMAL_NOTIFY。
3. 历史遗留的"库里写着 PASS 但没有证据"的行，同样不能开正式通知、不能产 FORMAL 信号。
4. 客户端不能通过 PATCH lifecycle 绕过证据要求。
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any, Dict, List
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import database
from engine.deployments import deployment_runner
from engine.dsl_compiler import compile_strategy_dsl
from engine.evidence_provenance import build_strategy_evidence_envelope
from engine.factors import record_research_trial
from engine.risk_overlay import RiskOverlayConfig
from engine.strategy_verdict import evaluate_version_row
from engine.universe_scope import SCOPE_MODE_FULL, resolve_universe_scope
from main import app
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineResearchTrial,
    EngineStrategyVersion,
    EngineVirtualPosition,
)

SAMPLE_DSL = json.dumps(
    {
        "name_zh": "Phase0 准入测试策略",
        "universe": "custom",
        "rebalance": "weekly",
        "top_n": 1,
        "weight_scheme": "equal",
        "filter": "close > 0",
        "order_by": "rank(ret_5d)",
    },
    ensure_ascii=False,
)

GUARDIAN_EXIT_DSL = json.dumps(
    {
        "name_zh": "守护暂停风险退出测试",
        "universe": "custom",
        "rebalance": "daily",
        "top_n": 1,
        "weight_scheme": "equal",
        "filter": "close > 150",
        "order_by": "rank(ret_5d)",
    },
    ensure_ascii=False,
)

# 服务端 PASS 所需的完整证据（样本外 + 独立保留区 + 过拟合/成本/未来函数检验）
COMPLETE_OOS: Dict[str, Any] = {
    "total_return_pct": 18.4,
    "sharpe_ratio": 1.25,
    "max_drawdown_pct": 9.2,
    "trade_count": 42,
    "dsr_pct": 95.0,
    "pbo": 0.21,
    "stress_2x_return_pct": 4.6,
    "lookahead_flips": 0,
}
COMPLETE_HOLDOUT: Dict[str, Any] = {
    "total_return_pct": 7.6,
    "sharpe_ratio": 1.05,
    "max_drawdown_pct": 5.4,
    "trade_count": 22,
}


def _make_bars(n: int = 70, start: float = 100.0, drift: float = 0.003) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    cur = date(2025, 1, 2)
    px = start
    while len(bars) < n:
        if cur.weekday() < 5:
            o = px * 1.001
            c = max(2.0, o * (1.0 + drift))
            bars.append(
                {
                    "date": cur.isoformat(),
                    "open": round(o, 4),
                    "high": round(max(o, c) * 1.006, 4),
                    "low": round(min(o, c) * 0.994, 4),
                    "close": round(c, 4),
                    "volume": 5_000_000.0,
                }
            )
            px = c
        cur += timedelta(days=1)
    return bars


@pytest.fixture(scope="module")
def client() -> TestClient:
    database.init_db()
    return TestClient(app)


def _freeze(client: TestClient, payload: Dict[str, Any]) -> Dict[str, Any]:
    body = {
        "kind": "dsl_cross_section",
        "name_zh": f"Phase0-{payload.get('name_zh', '测试')}",
        "source_code": SAMPLE_DSL,
        **payload,
    }
    r = client.post("/api/engine/versions", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _create_evidence_run(
    *,
    metrics_oos: Dict[str, Any],
    metrics_holdout: Dict[str, Any],
    source_code: str = SAMPLE_DSL,
    interval: str = "1d",
    code_hash: str | None = None,
    params: Dict[str, Any] | None = None,
    universe_ref: str = "custom",
    data_source: str = "SERVER_MARKET_DATA",
    holdout_polluted: bool = False,
    holdout_window_key: str | None = None,
) -> str:
    compiled = compile_strategy_dsl(source_code)
    actual_code_hash = code_hash or compiled.code_hash
    actual_params = dict(params or {})
    dataset_scope_fingerprint = f"scope-{actual_code_hash[:26]}"
    evidence_config = {
        "config_version": 1,
        "initial_capital": 100000.0,
        "interval": interval,
    }
    envelope = build_strategy_evidence_envelope(
        kind="dsl_cross_section",
        code_hash=actual_code_hash,
        params=actual_params,
        interval=interval,
        oos_metrics=metrics_oos,
        holdout_metrics=metrics_holdout,
        full_metrics=metrics_oos,
        dataset_scope_fingerprint=dataset_scope_fingerprint,
        dataset_content_fingerprint="c" * 64,
        data_source=data_source,
        data_as_of="2026-01-30",
        evidence_config=evidence_config,
        execution_config={
            "config_version": 1,
            "kind": "dsl_cross_section",
            "interval": interval,
            "initial_capital": 100000.0,
            "max_single_weight": 0.35,
            "stop_loss_pct": None,
            "realistic_costs": True,
            "cost_multiplier": 1.0,
            "warmup_bars": 30,
            "rebalance": compiled.rebalance,
            "top_n": compiled.top_n,
            "weight_scheme": compiled.weight_scheme,
            "risk_overlay": RiskOverlayConfig().to_dict(),
            "benchmark_symbol": "QQQ",
        },
        universe_symbols=["AAPL", "MSFT"],
    )
    trial = record_research_trial(
        run_kind="EVOLUTION_SEARCH",
        name_zh="Phase0 服务端证据",
        kind="dsl_cross_section",
        code_hash=actual_code_hash,
        universe_ref=universe_ref,
        dataset_fingerprint=dataset_scope_fingerprint,
        holdout_window_key=holdout_window_key or f"phase0-evidence|{uuid4()}",
        holdout_unsealed=True,
        holdout_polluted=holdout_polluted,
        status="SUCCEEDED",
        metrics=envelope,
    )
    assert trial["experiment_uid"], trial
    return str(trial["experiment_uid"])


def _insert_active_formal_signal(
    *,
    deployment: Dict[str, Any],
    version: Dict[str, Any],
    action: str = "ENTRY",
) -> int:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        token = uuid4().hex
        signal = EngineFormalSignal(
            signal_uid=f"sig_state_guard_{token}",
            dedupe_key=f"phase0:state:{token}",
            deployment_id=deployment["id"],
            version_id=version["id"],
            version_tag=version["version_tag"],
            strategy_name_zh=version["name_zh"],
            classification="FORMAL",
            symbol="AAPL",
            symbol_name="Apple",
            market="US",
            timeframe="1d",
            bar_date=date.today().isoformat(),
            valid_until_date=(date.today() + timedelta(days=30)).isoformat(),
            action=action,
            prev_weight_pct=0.0,
            target_weight_pct=10.0,
            reference_price=100.0,
            price_kind="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
            invalidation_price=95.0,
            data_quality="SERVER_MARKET_DATA",
            opportunity_status="ACTIVE",
            execution_status="VIRTUAL_PENDING",
            delivery_status="NOT_CONFIGURED",
            outcome_status="PENDING_WINDOW",
            reason_zh="状态撤销测试",
            detail_json="{}",
        )
        db.add(signal)
        db.commit()
        db.refresh(signal)
        return int(signal.id)
    finally:
        db.close()


def test_client_verdict_is_ignored_and_formal_notify_blocked(client):
    ver = _freeze(
        client,
        {
            "name_zh": "客户端自称PASS",
            "verdict": "PASS",
            # 即使把一份看起来完整的指标直接塞进请求体，没有服务端运行编号也不能采用。
            "metrics_oos": COMPLETE_OOS,
            "metrics_holdout": COMPLETE_HOLDOUT,
        },
    )
    # 服务端重算：没有可核验的运行记录 → WARN，且不得 VALIDATED。
    assert ver["verdict"] == "WARN", ver
    assert ver["lifecycle_status"] == "DRAFT", ver
    assert "证据不足" in (ver["verdict_summary_zh"] or "")
    assert ver["metrics_oos"] is None
    assert ver["evidence_run_id"] is None

    r_formal = client.post("/api/engine/deployments", json={"version_id": ver["id"], "mode": "FORMAL_NOTIFY"})
    assert r_formal.status_code == 400
    assert "准入拦截" in r_formal.text

    # 研究观察/虚拟盘仍可用，但不得产生 FORMAL 分级
    r_virtual = client.post(
        "/api/engine/deployments",
        json={"version_id": ver["id"], "mode": "VIRTUAL_PAPER", "initial_capital": 100000.0},
    )
    assert r_virtual.status_code == 200, r_virtual.text
    assert r_virtual.json()["classification"] == "RESEARCH_OBSERVE"
    client.patch(f"/api/engine/deployments/{r_virtual.json()['id']}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


def test_complete_evidence_earns_pass_and_formal_notify(client):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    ver = _freeze(
        client,
        {
            "name_zh": "证据完整",
            "verdict": "REJECT",  # 客户端说 REJECT 也不能阻止服务端按证据给出 PASS
            "evidence_run_id": evidence_run_id,
        },
    )
    assert ver["verdict"] == "PASS", ver
    assert ver["lifecycle_status"] == "VALIDATED", ver
    assert ver["evidence_run_id"] == evidence_run_id
    assert "通过" in (ver["verdict_summary_zh"] or "")

    r_mismatch = client.post(
        "/api/engine/deployments",
        json={
            "version_id": ver["id"],
            "mode": "FORMAL_NOTIFY",
            "initial_capital": 250000.0,
        },
    )
    assert r_mismatch.status_code == 400, r_mismatch.text
    assert "资金与证据运行配置不一致" in r_mismatch.text

    r_formal = client.post("/api/engine/deployments", json={"version_id": ver["id"], "mode": "FORMAL_NOTIFY"})
    assert r_formal.status_code == 200, r_formal.text
    assert r_formal.json()["classification"] == "FORMAL"
    client.patch(f"/api/engine/deployments/{r_formal.json()['id']}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


def test_non_server_data_and_polluted_holdout_never_earn_formal_admission(client):
    cases = [
        (
            "客户端行情证据",
            _create_evidence_run(
                metrics_oos=COMPLETE_OOS,
                metrics_holdout=COMPLETE_HOLDOUT,
                data_source="CLIENT_OVERRIDE",
            ),
            "非服务端行情",
        ),
        (
            "污染保留集证据",
            _create_evidence_run(
                metrics_oos=COMPLETE_OOS,
                metrics_holdout=COMPLETE_HOLDOUT,
                holdout_polluted=True,
            ),
            "重复解封",
        ),
    ]
    for name_zh, evidence_run_id, expected_reason in cases:
        ver = _freeze(
            client,
            {
                "name_zh": name_zh,
                "evidence_run_id": evidence_run_id,
            },
        )
        assert ver["verdict"] == "WARN", ver
        assert ver["lifecycle_status"] == "DRAFT", ver
        assert ver["evidence_run_id"] == evidence_run_id, ver
        assert ver["metrics_oos"] is not None, ver
        assert expected_reason in (ver["verdict_summary_zh"] or ""), ver
        blocked = client.post(
            "/api/engine/deployments",
            json={"version_id": ver["id"], "mode": "FORMAL_NOTIFY"},
        )
        assert blocked.status_code == 400, blocked.text
        client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


def test_one_evidence_run_is_verified_separately_for_each_version_identity(client):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    matching = _freeze(
        client,
        {"name_zh": "同证据参数一致", "evidence_run_id": evidence_run_id},
    )
    mismatched = _freeze(
        client,
        {
            "name_zh": "同证据参数不一致",
            "params": {"top_n": 2},
            "evidence_run_id": evidence_run_id,
        },
    )
    assert matching["verdict"] == "PASS", matching
    assert mismatched["verdict"] == "WARN", mismatched

    listed = client.get("/api/engine/versions", params={"limit": 200}).json()["items"]
    by_id = {item["id"]: item for item in listed}
    assert by_id[matching["id"]]["verdict"] == "PASS", by_id[matching["id"]]
    assert by_id[mismatched["id"]]["verdict"] == "WARN", by_id[mismatched["id"]]

    client.patch(f"/api/engine/versions/{matching['id']}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{mismatched['id']}", json={"is_archived": True})


def test_missing_unknown_and_identity_mismatched_runs_are_only_drafts(client):
    actual_hash = compile_strategy_dsl(SAMPLE_DSL).code_hash
    cases = [
        {"name_zh": "未知运行编号", "evidence_run_id": "trl_does_not_exist"},
        {
            "name_zh": "代码哈希不符",
            "evidence_run_id": _create_evidence_run(
                metrics_oos=COMPLETE_OOS,
                metrics_holdout=COMPLETE_HOLDOUT,
                code_hash="0" * 64,
            ),
        },
        {
            "name_zh": "参数不符",
            "params": {"top_n": 2},
            "evidence_run_id": _create_evidence_run(
                metrics_oos=COMPLETE_OOS,
                metrics_holdout=COMPLETE_HOLDOUT,
                params={},
            ),
        },
        {
            "name_zh": "周期不符",
            "interval": "1d",
            "evidence_run_id": _create_evidence_run(
                metrics_oos=COMPLETE_OOS,
                metrics_holdout=COMPLETE_HOLDOUT,
                interval="4h",
            ),
        },
        {
            "name_zh": "股票池不符",
            "universe_ref": "custom",
            "evidence_run_id": _create_evidence_run(
                metrics_oos=COMPLETE_OOS,
                metrics_holdout=COMPLETE_HOLDOUT,
                universe_ref="group:02｜半导体与存储",
            ),
        },
    ]
    for case in cases:
        ver = _freeze(
            client,
            {
                **case,
                # 客户端同时提交完整指标，也必须被忽略。
                "metrics_oos": COMPLETE_OOS,
                "metrics_holdout": COMPLETE_HOLDOUT,
                "metrics_full": COMPLETE_OOS,
            },
        )
        assert ver["verdict"] == "WARN", (case["name_zh"], ver)
        assert ver["lifecycle_status"] == "DRAFT", (case["name_zh"], ver)
        assert ver["metrics_oos"] is None, (case["name_zh"], ver)
        assert ver["evidence_run_id"] is None, (case["name_zh"], ver)
        client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})
    assert actual_hash


def test_lookahead_flips_force_reject(client):
    bad = dict(COMPLETE_OOS, lookahead_flips=2)
    evidence_run_id = _create_evidence_run(
        metrics_oos=bad,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    ver = _freeze(
        client,
        {"name_zh": "未来函数", "verdict": "PASS", "evidence_run_id": evidence_run_id},
    )
    assert ver["verdict"] == "REJECT", ver
    assert ver["lifecycle_status"] == "DRAFT"
    assert "未来函数" in (ver["verdict_summary_zh"] or "")
    r_formal = client.post("/api/engine/deployments", json={"version_id": ver["id"], "mode": "FORMAL_NOTIFY"})
    assert r_formal.status_code == 400
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


@pytest.mark.parametrize(
    ("missing_field", "expected_reason"),
    [
        ("lookahead_flips", "未来函数检验"),
        ("dsr_pct", "DSR"),
        ("pbo", "PBO"),
        ("stress_2x_return_pct", "两倍成本"),
    ],
)
def test_missing_causality_or_overfit_evidence_never_earns_formal_admission(
    client,
    missing_field,
    expected_reason,
):
    incomplete = dict(COMPLETE_OOS)
    incomplete.pop(missing_field)
    evidence_run_id = _create_evidence_run(
        metrics_oos=incomplete,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    ver = _freeze(
        client,
        {
            "name_zh": f"缺少{missing_field}证据",
            "evidence_run_id": evidence_run_id,
        },
    )
    assert ver["verdict"] == "WARN", (missing_field, ver)
    assert ver["lifecycle_status"] == "DRAFT", (missing_field, ver)
    assert expected_reason in (ver["verdict_summary_zh"] or ""), (missing_field, ver)
    blocked = client.post(
        "/api/engine/deployments",
        json={"version_id": ver["id"], "mode": "FORMAL_NOTIFY"},
    )
    assert blocked.status_code == 400, (missing_field, blocked.text)
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


def test_patch_lifecycle_cannot_bypass_evidence(client):
    ver = _freeze(client, {"name_zh": "生命周期绕过", "verdict": "PASS"})
    for status in ("VALIDATED", "LIVE"):
        r = client.patch(f"/api/engine/versions/{ver['id']}", json={"lifecycle_status": status})
        assert r.status_code == 400, f"{status} 不应被允许: {r.text}"
        assert "LIFECYCLE_EVIDENCE_REQUIRED" in r.text
    # 研究跟踪/虚拟盘状态不属于正式准入，允许设置
    for status in ("SIGNAL_TRACKING", "PAPER"):
        r_ok = client.patch(f"/api/engine/versions/{ver['id']}", json={"lifecycle_status": status})
        assert r_ok.status_code == 200, f"{status} 应被允许: {r_ok.text}"
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


def test_persisted_evidence_is_revalidated_against_current_version_identity(client):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    ver = _freeze(
        client,
        {
            "name_zh": "证据复核不可跳过",
            "evidence_run_id": evidence_run_id,
        },
    )
    assert ver["lifecycle_status"] == "VALIDATED", ver

    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategyVersion).filter_by(id=ver["id"]).one()
        # 模拟旧数据或数据库被篡改：版本参数已与原始服务端证据不一致。
        row.params_json = json.dumps({"top_n": 2}, sort_keys=True)
        db.commit()
        db.refresh(row)
        recheck = evaluate_version_row(row)
    finally:
        db.close()

    assert recheck["verdict"] == "WARN", recheck
    assert recheck["formal_eligible"] is False, recheck
    assert recheck["checks"]["evidence_verified"] is False, recheck
    assert "参数" in recheck["summary_zh"], recheck
    r_formal = client.post(
        "/api/engine/deployments",
        json={"version_id": ver["id"], "mode": "FORMAL_NOTIFY"},
    )
    assert r_formal.status_code == 400, r_formal.text
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


def test_legacy_pass_row_without_evidence_cannot_emit_formal(client):
    """历史数据里已经写着 verdict=PASS / VALIDATED 但没有指标的行，也必须被服务端拦下。"""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = EngineStrategyVersion(
            version_tag="legacy-pass",
            name_zh="历史遗留PASS无证据",
            kind="dsl_cross_section",
            universe_ref="custom",
            benchmark_symbol="NVDA",
            code_hash="legacy" + "0" * 58,
            source_code_snapshot=SAMPLE_DSL,
            params_json="{}",
            metrics_oos_json=json.dumps(COMPLETE_OOS),
            metrics_holdout_json=json.dumps(COMPLETE_HOLDOUT),
            metrics_full_json=json.dumps(COMPLETE_OOS),
            verdict="PASS",
            verdict_summary_zh="历史客户端写入",
            lifecycle_status="VALIDATED",
            is_archived=False,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        legacy_id = row.id
    finally:
        db.close()

    r_formal = client.post("/api/engine/deployments", json={"version_id": legacy_id, "mode": "FORMAL_NOTIFY"})
    assert r_formal.status_code == 400, r_formal.text
    assert "服务端复核" in r_formal.text

    r_virtual = client.post(
        "/api/engine/deployments",
        json={"version_id": legacy_id, "mode": "VIRTUAL_PAPER", "initial_capital": 100000.0},
    )
    assert r_virtual.status_code == 200, r_virtual.text
    dep = r_virtual.json()
    assert dep["classification"] == "RESEARCH_OBSERVE"
    try:
        bars = _make_bars(60)
        r_step = client.post(
            f"/api/engine/deployments/{dep['id']}/step",
            json={"bars_by_symbol": {"NVDA": bars}, "lookback_bars": 5},
        )
        assert r_step.status_code == 200, r_step.text
        assert r_step.json()["deployment"]["status"] in ("RUNNING", "DATA_BLOCKED", "PAUSED")
        sigs = client.get("/api/engine/formal-signals", params={"deployment_id": dep["id"]}).json()
        assert all(s["classification"] == "RESEARCH_OBSERVE" for s in sigs.get("items", [])), sigs
    finally:
        client.patch(f"/api/engine/deployments/{dep['id']}", json={"is_archived": True})
        client.patch(f"/api/engine/versions/{legacy_id}", json={"is_archived": True})


def test_intraday_versions_must_meet_the_intraday_trade_threshold(client):
    """分钟/小时策略的最低成交笔数是 30，不能因为复核入口不知道周期就按日线 20 放行。"""
    intraday_oos = dict(COMPLETE_OOS, trade_count=25)  # 日线够 20，分钟不够 30

    intraday_evidence = _create_evidence_run(
        metrics_oos=intraday_oos,
        metrics_holdout=COMPLETE_HOLDOUT,
        interval="4h",
    )
    ver = _freeze(
        client,
        {
            "name_zh": "4小时策略25笔",
            "interval": "4h",
            "evidence_run_id": intraday_evidence,
        },
    )
    assert ver["interval"] == "4h", ver
    assert ver["verdict"] == "WARN", ver
    assert ver["lifecycle_status"] == "DRAFT", ver
    r = client.patch(f"/api/engine/versions/{ver['id']}", json={"lifecycle_status": "VALIDATED"})
    assert r.status_code == 400, r.text
    assert "LIFECYCLE_EVIDENCE_REQUIRED" in r.text

    # 同样 25 笔的日线策略应当通过：门槛按周期区分，不是一刀切放宽或收紧。
    daily_evidence = _create_evidence_run(
        metrics_oos=intraday_oos,
        metrics_holdout=COMPLETE_HOLDOUT,
        interval="1d",
    )
    daily = _freeze(
        client,
        {
            "name_zh": "日线策略25笔",
            "interval": "1d",
            "evidence_run_id": daily_evidence,
        },
    )
    assert daily["interval"] == "1d", daily
    assert daily["verdict"] == "PASS", daily

    client.patch(f"/api/engine/versions/{daily['id']}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


def test_version_bound_execution_config_tampering_loses_formal_admission(client):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    version = _freeze(
        client,
        {"name_zh": "执行配置防篡改", "evidence_run_id": evidence_run_id},
    )
    assert version["verdict"] == "PASS", version["verdict_summary_zh"]

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategyVersion).filter_by(id=version["id"]).one()
        execution_config = json.loads(row.evidence_execution_config_json)
        execution_config["max_single_weight"] = 0.05
        row.evidence_execution_config_json = json.dumps(execution_config)
        db.commit()
        recheck = evaluate_version_row(row)
    finally:
        db.close()

    assert recheck["verdict"] == "WARN", recheck
    assert recheck["formal_eligible"] is False, recheck
    assert recheck["checks"]["evidence_verified"] is True, recheck
    assert "执行配置" in recheck["summary_zh"], recheck
    client.patch(f"/api/engine/versions/{version['id']}", json={"is_archived": True})


def test_later_holdout_reuse_revokes_earlier_admission(client):
    universe_ref = "custom"
    window_key = f"custom-holdout-retrospective|{uuid4()}|2025-01-01..2025-03-01"
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
        universe_ref=universe_ref,
        holdout_window_key=window_key,
    )
    version = _freeze(
        client,
        {
            "name_zh": "保留集污染回溯",
            "evidence_run_id": evidence_run_id,
        },
    )
    assert version["verdict"] == "PASS", version["verdict_summary_zh"]

    compiled = compile_strategy_dsl(SAMPLE_DSL)
    dataset_scope_fingerprint = f"scope-{compiled.code_hash[:26]}"
    for idx in range(3):
        record_research_trial(
            run_kind="EVOLUTION_SEARCH",
            name_zh=f"重复保留区试探 {idx + 2}",
            kind="dsl_cross_section",
            code_hash=compiled.code_hash,
            universe_ref=universe_ref,
            dataset_fingerprint=dataset_scope_fingerprint,
            holdout_window_key=window_key,
            holdout_unsealed=True,
            status="SUCCEEDED",
            metrics={"attempt": idx + 2},
        )

    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategyVersion).filter_by(id=version["id"]).one()
        recheck = evaluate_version_row(row)
    finally:
        db.close()
    assert recheck["formal_eligible"] is False, recheck
    assert recheck["verdict"] == "WARN", recheck
    assert "polluted" in recheck["summary_zh"], recheck
    client.patch(f"/api/engine/versions/{version['id']}", json={"is_archived": True})


def test_deleted_evidence_revokes_existing_active_formal_signal(client):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    version = _freeze(
        client,
        {"name_zh": "证据删除后撤销信号", "evidence_run_id": evidence_run_id},
    )
    deployment = client.post(
        "/api/engine/deployments",
        json={
            "version_id": version["id"],
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
        },
    ).json()
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        signal = EngineFormalSignal(
            signal_uid="sig_revoke_phase0",
            dedupe_key="phase0:revoke:existing",
            deployment_id=deployment["id"],
            version_id=version["id"],
            version_tag=version["version_tag"],
            strategy_name_zh=version["name_zh"],
            classification="FORMAL",
            symbol="AAPL",
            symbol_name="Apple",
            market="US",
            timeframe="1d",
            bar_date=date.today().isoformat(),
            valid_until_date=(date.today() + timedelta(days=30)).isoformat(),
            action="ENTRY",
            prev_weight_pct=0.0,
            target_weight_pct=10.0,
            reference_price=100.0,
            price_kind="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
            invalidation_price=95.0,
            data_quality="SERVER_MARKET_DATA",
            opportunity_status="ACTIVE",
            execution_status="VIRTUAL_PENDING",
            delivery_status="NOT_CONFIGURED",
            outcome_status="PENDING_WINDOW",
            reason_zh="测试证据撤销",
            detail_json="{}",
        )
        db.add(signal)
        db.query(EngineResearchTrial).filter_by(
            experiment_uid=evidence_run_id
        ).delete(synchronize_session=False)
        db.commit()
        signal_id = signal.id
    finally:
        db.close()

    ledger = client.get(
        "/api/engine/formal-signals",
        params={"deployment_id": deployment["id"], "opportunity_status": "ALL"},
    ).json()
    revoked = next(item for item in ledger["items"] if item["id"] == signal_id)
    assert revoked["opportunity_status"] == "REVOKED", revoked
    assert revoked["execution_status"] == "BLOCKED_BY_EVIDENCE", revoked
    client.patch(
        f"/api/engine/deployments/{deployment['id']}",
        json={"is_archived": True},
    )
    client.patch(f"/api/engine/versions/{version['id']}", json={"is_archived": True})


@pytest.mark.parametrize(
    "state",
    [
        "deployment_archived",
        "deployment_stopped",
        "deployment_paused",
        "version_archived",
    ],
)
def test_non_running_or_archived_strategy_revokes_existing_formal_signal(client, state):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    version = _freeze(
        client,
        {"name_zh": f"状态撤销-{state}", "evidence_run_id": evidence_run_id},
    )
    deployment = client.post(
        "/api/engine/deployments",
        json={
            "version_id": version["id"],
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
        },
    ).json()
    signal_id = _insert_active_formal_signal(
        deployment=deployment,
        version=version,
    )

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        dep_row = db.get(EngineDeployment, deployment["id"])
        ver_row = db.get(EngineStrategyVersion, version["id"])
        assert dep_row is not None and ver_row is not None
        if state == "deployment_archived":
            dep_row.is_archived = True
        elif state == "deployment_stopped":
            dep_row.status = "STOPPED"
        elif state == "deployment_paused":
            dep_row.status = "PAUSED"
            dep_row.guardian_state = "PAUSED_BY_GUARDIAN"
        else:
            ver_row.is_archived = True
        db.commit()
    finally:
        db.close()

    ledger = client.get(
        "/api/engine/formal-signals",
        params={"deployment_id": deployment["id"], "opportunity_status": "ALL"},
    ).json()
    revoked = next(item for item in ledger["items"] if item["id"] == signal_id)
    assert revoked["opportunity_status"] == "REVOKED", revoked
    assert revoked["execution_status"] == "BLOCKED_BY_EVIDENCE", revoked
    from engine.opportunity_mailer import dispatch_opportunity_alert_emails

    email_result = dispatch_opportunity_alert_emails(
        [signal_id],
        force_resend=True,
        override_recipients=["ops@example.com"],
    )
    assert email_result["status"] == "NO_FORMAL_SIGNALS", email_result
    assert email_result["attempted"] is False, email_result

    client.patch(
        f"/api/engine/deployments/{deployment['id']}",
        json={"is_archived": True},
    )
    client.patch(
        f"/api/engine/versions/{version['id']}",
        json={"is_archived": True},
    )


def test_guardian_pause_keeps_risk_exit_formal_and_deliverable(client, monkeypatch):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    version = _freeze(
        client,
        {"name_zh": "守护暂停保留退出", "evidence_run_id": evidence_run_id},
    )
    deployment = client.post(
        "/api/engine/deployments",
        json={
            "version_id": version["id"],
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
        },
    ).json()
    entry_id = _insert_active_formal_signal(
        deployment=deployment,
        version=version,
        action="ENTRY",
    )
    exit_id = _insert_active_formal_signal(
        deployment=deployment,
        version=version,
        action="EXIT",
    )

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        dep_row = db.get(EngineDeployment, deployment["id"])
        assert dep_row is not None
        dep_row.status = "PAUSED"
        dep_row.guardian_state = "PAUSED_BY_GUARDIAN"
        db.commit()
    finally:
        db.close()

    ledger = client.get(
        "/api/engine/formal-signals",
        params={"deployment_id": deployment["id"], "opportunity_status": "ALL"},
    ).json()
    by_id = {item["id"]: item for item in ledger["items"]}
    assert by_id[entry_id]["opportunity_status"] == "REVOKED", by_id[entry_id]
    assert by_id[exit_id]["opportunity_status"] == "ACTIVE", by_id[exit_id]

    from engine import opportunity_mailer

    sent = SimpleNamespace(
        ok=True,
        status="SENT",
        delivery_stage="PROVIDER_ACCEPTED",
        provider="resend",
        message_id="mail_guardian_exit",
        error=None,
    )
    monkeypatch.setattr(opportunity_mailer.settings, "EMAIL_PROVIDER", "auto")
    monkeypatch.setattr(
        opportunity_mailer.settings,
        "RESEND_API_KEY",
        "re_example_placeholder",
    )
    monkeypatch.setattr(opportunity_mailer, "send_email", lambda _payload: sent)
    email_result = opportunity_mailer.dispatch_opportunity_alert_emails(
        [entry_id, exit_id],
        force_resend=True,
        override_recipients=["ops@example.com"],
    )
    assert email_result["status"] == "SENT", email_result
    assert email_result["signals_count"] == 1, email_result

    client.patch(
        f"/api/engine/deployments/{deployment['id']}",
        json={"is_archived": True},
    )
    client.patch(
        f"/api/engine/versions/{version['id']}",
        json={"is_archived": True},
    )


def test_paused_deployment_can_advance_and_emit_new_risk_exit_but_not_entries(client):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
        source_code=GUARDIAN_EXIT_DSL,
    )
    version = _freeze(
        client,
        {
            "name_zh": "暂停后继续生成退出",
            "source_code": GUARDIAN_EXIT_DSL,
            "evidence_run_id": evidence_run_id,
        },
    )
    deployment = client.post(
        "/api/engine/deployments",
        json={
            "version_id": version["id"],
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
        },
    ).json()

    stable_aapl = _make_bars(n=70, start=200.0, drift=0.0)
    stable_msft = _make_bars(n=70, start=220.0, drift=0.0)
    first_step = client.post(
        f"/api/engine/deployments/{deployment['id']}/step",
        json={
            "bars_by_symbol": {
                "AAPL": stable_aapl[:60],
                "MSFT": stable_msft[:60],
            },
            "lookback_bars": 10,
        },
    )
    assert first_step.status_code == 200, first_step.text

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        assert db.query(EngineVirtualPosition).filter_by(
            deployment_id=deployment["id"]
        ).count() > 0
        dep_row = db.get(EngineDeployment, deployment["id"])
        assert dep_row is not None
        dep_row.status = "PAUSED"
        dep_row.guardian_state = "PAUSED_BY_GUARDIAN"
        db.commit()
    finally:
        db.close()

    crashing_aapl = json.loads(json.dumps(stable_aapl))
    crashing_msft = json.loads(json.dumps(stable_msft))
    for index in range(60, 70):
        for bars in (crashing_aapl, crashing_msft):
            close = 100.0 + index - 60
            bars[index].update(
                {
                    "open": close,
                    "high": close,
                    "low": close,
                    "close": close,
                    "volume": 6_000_000.0,
                }
            )
    paused_step = client.post(
        f"/api/engine/deployments/{deployment['id']}/step",
        json={
            "bars_by_symbol": {
                "AAPL": crashing_aapl,
                "MSFT": crashing_msft,
            },
            "lookback_bars": 10,
        },
    )
    assert paused_step.status_code == 200, paused_step.text
    body = paused_step.json()
    assert body.get("skipped_paused") is not True, body
    actions = {str(item.get("action") or "").upper() for item in body["new_signals"]}
    assert "EXIT" in actions, body
    assert not ({"ENTRY", "INCREASE"} & actions), body

    client.patch(
        f"/api/engine/deployments/{deployment['id']}",
        json={"is_archived": True},
    )
    client.patch(f"/api/engine/versions/{version['id']}", json={"is_archived": True})


def test_server_bars_can_formally_run_only_with_the_exact_bound_config(
    client, monkeypatch
):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    version = _freeze(
        client,
        {"name_zh": "服务端行情正式路径", "evidence_run_id": evidence_run_id},
    )
    deployment = client.post(
        "/api/engine/deployments",
        json={
            "version_id": version["id"],
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
        },
    ).json()
    assert deployment["classification"] == "FORMAL", deployment

    bars = {
        "AAPL": _make_bars(n=90, start=100.0, drift=0.002),
        "MSFT": _make_bars(n=90, start=300.0, drift=0.0015),
        "QQQ": _make_bars(n=90, start=400.0, drift=0.001),
    }
    monkeypatch.setattr(
        deployment_runner,
        "_resolve_frozen_scope",
        lambda **_kwargs: resolve_universe_scope(
            custom_symbols=["AAPL", "MSFT"],
            scope_mode=SCOPE_MODE_FULL,
        ),
    )
    monkeypatch.setattr(
        deployment_runner,
        "_fetch_bars_parallel",
        lambda symbols, period="1y": {
            str(symbol): bars[str(symbol)]
            for symbol in symbols
            if str(symbol) in bars
        },
    )

    step = client.post(
        f"/api/engine/deployments/{deployment['id']}/step",
        json={"lookback_bars": 5},
    )
    assert step.status_code == 200, step.text
    body = step.json()
    assert body["classification"] == "FORMAL", body
    assert body["data_source"] == "SERVER_MARKET_DATA", body
    assert body["evidence_verified"] is True, body
    assert body["new_signals"], body
    assert all(item["classification"] == "FORMAL" for item in body["new_signals"])

    monkeypatch.setattr(
        deployment_runner,
        "_resolve_frozen_scope",
        lambda **_kwargs: resolve_universe_scope(
            custom_symbols=["AAPL", "MSFT", "AVGO"],
            scope_mode=SCOPE_MODE_FULL,
        ),
    )
    bars["AVGO"] = _make_bars(n=90, start=180.0, drift=0.001)
    second_deployment = client.post(
        "/api/engine/deployments",
        json={
            "version_id": version["id"],
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
        },
    ).json()
    drifted = client.post(
        f"/api/engine/deployments/{second_deployment['id']}/step",
        json={"lookback_bars": 5},
    )
    assert drifted.status_code == 200, drifted.text
    drifted_body = drifted.json()
    assert drifted_body["classification"] == "RESEARCH_OBSERVE", drifted_body
    assert drifted_body["evidence_verified"] is False, drifted_body

    client.patch(
        f"/api/engine/deployments/{deployment['id']}",
        json={"is_archived": True},
    )
    client.patch(
        f"/api/engine/deployments/{second_deployment['id']}",
        json={"is_archived": True},
    )
    client.patch(f"/api/engine/versions/{version['id']}", json={"is_archived": True})


def test_one_stale_frozen_member_downgrades_the_whole_formal_run(client, monkeypatch):
    evidence_run_id = _create_evidence_run(
        metrics_oos=COMPLETE_OOS,
        metrics_holdout=COMPLETE_HOLDOUT,
    )
    version = _freeze(
        client,
        {"name_zh": "冻结股票池逐成员新鲜度", "evidence_run_id": evidence_run_id},
    )
    deployment = client.post(
        "/api/engine/deployments",
        json={
            "version_id": version["id"],
            "mode": "VIRTUAL_PAPER",
            "initial_capital": 100000.0,
        },
    ).json()
    assert deployment["classification"] == "FORMAL", deployment

    aapl_bars = _make_bars(n=90, start=100.0, drift=0.002)
    msft_bars = _make_bars(n=90, start=300.0, drift=0.0015)[:-12]
    bars = {
        "AAPL": aapl_bars,
        "MSFT": msft_bars,
        "QQQ": _make_bars(n=90, start=400.0, drift=0.001),
    }
    monkeypatch.setattr(
        deployment_runner,
        "_resolve_frozen_scope",
        lambda **_kwargs: resolve_universe_scope(
            custom_symbols=["AAPL", "MSFT"],
            scope_mode=SCOPE_MODE_FULL,
        ),
    )
    monkeypatch.setattr(
        deployment_runner,
        "_fetch_bars_parallel",
        lambda symbols, period="1y": {
            str(symbol): bars[str(symbol)]
            for symbol in symbols
            if str(symbol) in bars
        },
    )

    step = client.post(
        f"/api/engine/deployments/{deployment['id']}/step",
        json={
            "lookback_bars": 5,
            "enforce_freshness": True,
            "max_stale_days": 3,
            "as_of_today": aapl_bars[-1]["date"],
        },
    )
    assert step.status_code == 200, step.text
    body = step.json()
    assert body["classification"] == "RESEARCH_OBSERVE", body
    assert body["evidence_verified"] is False, body
    stale_symbols = {
        item["symbol"] for item in body["universe_freshness"]["issues"]
    }
    assert "MSFT" in stale_symbols, body
    assert "AAPL" not in stale_symbols, body
    assert all(item["classification"] == "RESEARCH_OBSERVE" for item in body["new_signals"])
    assert "降级为研究观察" in body["summary_plain_zh"], body

    client.patch(
        f"/api/engine/deployments/{deployment['id']}",
        json={"is_archived": True},
    )
    client.patch(f"/api/engine/versions/{version['id']}", json={"is_archived": True})
