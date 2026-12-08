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
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

import database
from main import app
from models.engine_models import EngineStrategyVersion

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


def test_client_verdict_is_ignored_and_formal_notify_blocked(client):
    ver = _freeze(client, {"name_zh": "客户端自称PASS", "verdict": "PASS"})
    # 服务端重算：没有 OOS/保留区/DSR/PBO/成本压力证据 → WARN，且不得 VALIDATED
    assert ver["verdict"] == "WARN", ver
    assert ver["lifecycle_status"] == "DRAFT", ver
    assert "证据不足" in (ver["verdict_summary_zh"] or "")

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
    ver = _freeze(
        client,
        {
            "name_zh": "证据完整",
            "verdict": "REJECT",  # 客户端说 REJECT 也不能阻止服务端按证据给出 PASS
            "metrics_oos": COMPLETE_OOS,
            "metrics_holdout": COMPLETE_HOLDOUT,
        },
    )
    assert ver["verdict"] == "PASS", ver
    assert ver["lifecycle_status"] == "VALIDATED", ver
    assert "通过" in (ver["verdict_summary_zh"] or "")

    r_formal = client.post("/api/engine/deployments", json={"version_id": ver["id"], "mode": "FORMAL_NOTIFY"})
    assert r_formal.status_code == 200, r_formal.text
    assert r_formal.json()["classification"] == "FORMAL"
    client.patch(f"/api/engine/deployments/{r_formal.json()['id']}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})


def test_lookahead_flips_force_reject(client):
    bad = dict(COMPLETE_OOS, lookahead_flips=2)
    ver = _freeze(
        client,
        {"name_zh": "未来函数", "verdict": "PASS", "metrics_oos": bad, "metrics_holdout": COMPLETE_HOLDOUT},
    )
    assert ver["verdict"] == "REJECT", ver
    assert ver["lifecycle_status"] == "DRAFT"
    assert "未来函数" in (ver["verdict_summary_zh"] or "")
    r_formal = client.post("/api/engine/deployments", json={"version_id": ver["id"], "mode": "FORMAL_NOTIFY"})
    assert r_formal.status_code == 400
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

    ver = _freeze(
        client,
        {
            "name_zh": "4小时策略25笔",
            "interval": "4h",
            "metrics_oos": intraday_oos,
            "metrics_holdout": COMPLETE_HOLDOUT,
        },
    )
    assert ver["interval"] == "4h", ver
    assert ver["verdict"] == "WARN", ver
    assert ver["lifecycle_status"] == "DRAFT", ver
    r = client.patch(f"/api/engine/versions/{ver['id']}", json={"lifecycle_status": "VALIDATED"})
    assert r.status_code == 400, r.text
    assert "LIFECYCLE_EVIDENCE_REQUIRED" in r.text

    # 同样 25 笔的日线策略应当通过：门槛按周期区分，不是一刀切放宽或收紧。
    daily = _freeze(
        client,
        {
            "name_zh": "日线策略25笔",
            "interval": "1d",
            "metrics_oos": intraday_oos,
            "metrics_holdout": COMPLETE_HOLDOUT,
        },
    )
    assert daily["interval"] == "1d", daily
    assert daily["verdict"] == "PASS", daily

    client.patch(f"/api/engine/versions/{daily['id']}", json={"is_archived": True})
    client.patch(f"/api/engine/versions/{ver['id']}", json={"is_archived": True})
