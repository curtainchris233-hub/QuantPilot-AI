"""独立账本复算的回归测试：既要能"通过"，也要能"抓假"。

- 现有部署账本必须自洽（现金 + 持仓市值 = 净值；按成交能重算出现金）；
- 人为篡改现金/净值后，检查器必须报 FAIL（否则这个检查就是摆设）。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

import database
from models.engine_models import EngineDeployment, EngineFormalSignal

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "verify_ledger_independent", _REPO_ROOT / "scripts" / "verify_ledger_independent.py"
)
assert _SPEC and _SPEC.loader
ledger = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ledger)


@pytest.fixture(scope="module", autouse=True)
def _init() -> None:
    database.init_db()


def test_seeded_ledger_is_self_consistent():
    result = ledger.verify()
    assert result["deployments"] >= 1
    failures = [item for item in result["checks"] if item["level"] == "FAIL"]
    assert failures == [], failures
    assert result["ok"] is True


def test_tampered_equity_is_detected():
    db = database.SessionLocal()
    try:
        dep = EngineDeployment(
            name_zh="账本自检-篡改用例",
            version_id=999_001,
            mode="VIRTUAL_PAPER",
            universe_ref="custom",
            benchmark_symbol="QQQ",
            timeframe="1d",
            initial_capital=100000.0,
            cash=100000.0,
            current_equity=100000.0,
            peak_equity=100000.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add(dep)
        db.commit()
        db.refresh(dep)
        dep.cash = 100050.0  # 现金被凭空改了 50，但没有任何成交
        db.commit()
        dep_id = int(dep.id)
    finally:
        db.close()

    result = ledger.verify(deployment_id=dep_id)
    codes = {item["code"] for item in result["checks"] if item["level"] == "FAIL"}
    assert "EQUITY_MISMATCH" in codes
    assert "CASH_RECONCILIATION_FAILED" in codes
    assert result["ok"] is False

    db = database.SessionLocal()
    try:
        db.query(EngineDeployment).filter(EngineDeployment.id == dep_id).delete()
        db.commit()
    finally:
        db.close()


def test_signal_claiming_a_fill_without_an_order_is_flagged():
    """信号声称"已模拟成交"，账本里却没有对应订单 —— 这就是虚假成交。"""
    db = database.SessionLocal()
    try:
        dep = EngineDeployment(
            name_zh="账本自检-信号与订单",
            version_id=999_002,
            mode="VIRTUAL_PAPER",
            universe_ref="custom",
            benchmark_symbol="QQQ",
            timeframe="1d",
            initial_capital=100000.0,
            cash=100000.0,
            current_equity=100000.0,
            peak_equity=100000.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add(dep)
        db.commit()
        db.refresh(dep)
        sig = EngineFormalSignal(
            signal_uid="sig_ledger_selfcheck_1",
            dedupe_key="ledger-selfcheck-1",
            deployment_id=int(dep.id),
            version_id=999_002,
            version_tag="v1",
            strategy_name_zh="账本自检策略",
            classification="RESEARCH_OBSERVE",
            symbol="TEST",
            symbol_name="TEST",
            market="US",
            timeframe="1d",
            bar_date="2026-12-07",
            valid_until_date="2099-12-31",
            action="ENTRY",
            prev_weight_pct=0.0,
            target_weight_pct=10.0,
            reference_price=100.0,
            execution_status="VIRTUAL_FILLED",
            opportunity_status="ACTIVE",
            reason_zh="账本自检用：声称成交但故意不写订单",
        )
        db.add(sig)
        db.commit()
        dep_id = int(dep.id)
        sig_id = int(sig.id)
    finally:
        db.close()

    result = ledger.verify(deployment_id=dep_id)
    codes = {item["code"] for item in result["checks"] if item["level"] == "FAIL"}
    assert "SIGNAL_CLAIMS_FILL_WITHOUT_ORDER" in codes, result["checks"]
    assert result["ok"] is False

    db = database.SessionLocal()
    try:
        db.query(EngineFormalSignal).filter(EngineFormalSignal.id == sig_id).delete()
        db.query(EngineDeployment).filter(EngineDeployment.id == dep_id).delete()
        db.commit()
    finally:
        db.close()
