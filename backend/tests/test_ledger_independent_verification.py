"""独立账本复算的回归测试：既要能"通过"，也要能"抓假"。

- 现有部署账本必须自洽（现金 + 持仓市值 = 净值；按成交能重算出现金）；
- 人为篡改现金/净值后，检查器必须报 FAIL（否则这个检查就是摆设）。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

import database
from models.engine_models import EngineDeployment, EngineFormalSignal, EngineVirtualOrder, EngineVirtualPosition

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
    """不依赖本机残留数据：自建一个无成交、现金=净值的部署，必须通过复算。

    CI 上是全新数据库；旧断言要求"至少一个部署"，在干净环境会失败。
    """
    db = database.SessionLocal()
    try:
        dep = EngineDeployment(
            name_zh="账本自检-空账户",
            version_id=999_000,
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
        dep_id = int(dep.id)
    finally:
        db.close()

    try:
        result = ledger.verify(deployment_id=dep_id)
        assert result["deployments"] == 1
        failures = [item for item in result["checks"] if item["level"] == "FAIL"]
        assert failures == [], failures
        assert result["ok"] is True
    finally:
        db = database.SessionLocal()
        try:
            db.query(EngineDeployment).filter(EngineDeployment.id == dep_id).delete()
            db.commit()
        finally:
            db.close()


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


def _order(order_id: int, side: str, qty: float, price: float, fee: float = 0.0) -> dict:
    return {
        "id": order_id,
        "symbol": "TEST",
        "side": side,
        "status": "FILLED",
        "filled_qty": qty,
        "fill_price": price,
        "notional": qty * price,
        "fee": fee,
        "filled_bar_date": "2026-12-07",
        "signal_bar_date": "2026-12-04",
    }


def test_reconstruct_positions_matches_hand_calculation():
    positions, oversells = ledger.reconstruct_positions(
        [
            _order(1, "BUY", 100, 10.0, fee=1.0),
            _order(2, "SELL", 40, 12.0, fee=0.5),
        ]
    )
    state = positions["TEST"]
    assert state["qty"] == pytest.approx(60.0)
    assert state["avg"] == pytest.approx((100 * 10.0 + 1.0) / 100.0)
    assert state["realized"] == pytest.approx((12.0 - 10.01) * 40 - 0.5)
    assert oversells == []


def test_reconstruct_positions_flags_oversell():
    positions, oversells = ledger.reconstruct_positions([_order(1, "SELL", 200, 10.0)])
    assert positions["TEST"]["qty"] == 0.0
    assert len(oversells) == 1
    assert oversells[0]["sold_qty"] == 200.0
    assert oversells[0]["held_qty"] == 0.0


def test_position_cost_mismatch_is_flagged():
    db = database.SessionLocal()
    try:
        dep = EngineDeployment(
            name_zh="账本自检-成本价",
            version_id=999_003,
            mode="VIRTUAL_PAPER",
            universe_ref="custom",
            benchmark_symbol="QQQ",
            timeframe="1d",
            initial_capital=100000.0,
            cash=98999.0,
            current_equity=99999.0,
            peak_equity=100000.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add(dep)
        db.commit()
        db.refresh(dep)
        dep_id = int(dep.id)
        db.add(
            EngineVirtualOrder(
                order_uid="vord_ledger_selfcheck_1",
                deployment_id=dep_id,
                symbol="TEST",
                market="US",
                side="BUY",
                signal_bar_date="2026-12-04",
                filled_bar_date="2026-12-07",
                target_weight_pct=1.0,
                desired_qty=100.0,
                filled_qty=100.0,
                reference_close_price=10.0,
                raw_open_price=10.0,
                fill_price=10.0,
                notional=1000.0,
                fee=1.0,
                status="FILLED",
            )
        )
        db.add(
            EngineVirtualPosition(
                deployment_id=dep_id,
                symbol="TEST",
                market="US",
                currency="USD",
                quantity=100.0,
                avg_entry_price=10.01,
                last_price=10.0,
                market_value=1000.0,
                realized_pnl=0.0,
            )
        )
        db.commit()
    finally:
        db.close()

    ok = ledger.verify(deployment_id=dep_id)
    assert ok["ok"] is True, ok["checks"]

    db = database.SessionLocal()
    try:
        pos = db.query(EngineVirtualPosition).filter_by(deployment_id=dep_id, symbol="TEST").one()
        pos.avg_entry_price = 11.0
        db.commit()
    finally:
        db.close()

    bad = ledger.verify(deployment_id=dep_id)
    codes = {item["code"] for item in bad["checks"] if item["level"] == "FAIL"}
    assert "POSITION_AVG_MISMATCH" in codes
    assert bad["ok"] is False

    db = database.SessionLocal()
    try:
        db.query(EngineVirtualPosition).filter_by(deployment_id=dep_id).delete()
        db.query(EngineVirtualOrder).filter_by(deployment_id=dep_id).delete()
        db.query(EngineDeployment).filter(EngineDeployment.id == dep_id).delete()
        db.commit()
    finally:
        db.close()


def _fill_order(**overrides) -> dict:
    qty = overrides.pop("qty", 10.0)
    raw = overrides.pop("raw", 100.0)
    fill = overrides.pop("fill", 100.05)
    ref = overrides.pop("ref", 99.0)
    fee = overrides.pop("fee", 0.5)
    side = overrides.pop("side", "BUY")
    return {
        "side": side,
        "filled_qty": qty,
        "fill_price": fill,
        "raw_open_price": raw,
        "reference_close_price": ref,
        "notional": qty * fill,
        "fee": fee,
        "slippage_cost": abs(fill - raw) * qty,
        "slippage_bps": abs(fill - raw) / raw * 10000.0,
        "gap_plus_slip_bps": (
            (fill - ref) / ref * 10000.0 if side == "BUY" else (ref - fill) / ref * 10000.0
        ),
        **overrides,
    }


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_fill_costs_accept_consistent_buy_and_sell(side):
    fill = 100.05 if side == "BUY" else 99.95
    assert ledger.check_fill_costs(_fill_order(side=side, fill=fill), realistic_costs=True) == []


def test_fill_cost_direction_is_enforced():
    bad_buy = ledger.check_fill_costs(_fill_order(fill=99.9), realistic_costs=True)
    assert [item["code"] for item in bad_buy] == ["SLIPPAGE_DIRECTION"]
    bad_sell = ledger.check_fill_costs(
        _fill_order(side="SELL", fill=100.05), realistic_costs=True
    )
    assert "SLIPPAGE_DIRECTION" in [item["code"] for item in bad_sell]


def test_slippage_and_gap_bookkeeping_must_match_the_fill():
    order = _fill_order()
    order["slippage_bps"] = 99.0
    order["gap_plus_slip_bps"] = 999.0
    codes = {item["code"] for item in ledger.check_fill_costs(order, realistic_costs=True)}
    assert {"SLIPPAGE_BPS_MISMATCH", "GAP_BPS_MISMATCH"} <= codes


def test_realistic_costs_must_charge_a_plausible_fee():
    zero = ledger.check_fill_costs(_fill_order(fee=0.0), realistic_costs=True)
    assert [item["code"] for item in zero] == ["ZERO_FEE_ON_REALISTIC"]
    # 非真实成本模式允许自定义费用为 0
    assert ledger.check_fill_costs(_fill_order(fee=0.0), realistic_costs=False) == []
    too_high = ledger.check_fill_costs(
        _fill_order(qty=1.0, fill=100.0, fee=10.0), realistic_costs=True
    )
    assert "FEE_OUT_OF_RANGE" in [item["code"] for item in too_high]
