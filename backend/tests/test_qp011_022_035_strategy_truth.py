"""QP-011 / QP-022 / QP-035 truthfulness and point-in-time regression tests."""

from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import database
from api.backtest import build_backtest_research_verdict
from backtest.factor_availability import (
    build_panel_factor_availability,
    build_strategy_factor_availability,
)
from data_gateway.as_of_contract import (
    PointInTimeError,
    assert_no_future_leakage,
    future_leakage_records,
    latest_known_observations_as_of,
    latest_status_as_of,
    preserve_missing_value,
    replay_registry_members_as_of,
)
from data_gateway.pit_fundamentals import apply_fundamentals_pit_guard
from data_gateway.pit_release_gate import evaluate_pit_release_gate
from engine.portfolio_runner import (
    execute_evolution_request,
    execute_portfolio_backtest_request,
)
from engine.factors import evaluate_factors_cross_section
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from intelligence.anomaly_radar import filter_events_as_of, make_pit_intelligence_event
from jobs.runner import LocalJobManager
from main import app
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
)


def _bars(n: int = 180, *, start: float = 100.0, phase: float = 0.0) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    day = datetime(2025, 1, 2)
    close = start
    idx = 0
    while len(out) < n:
        if day.weekday() < 5:
            ret = 0.0012 + 0.012 * math.sin(idx * 0.17 + phase)
            op = close * (1.0 + 0.0018 * math.cos(idx * 0.11 + phase))
            cl = max(2.0, op * (1.0 + ret))
            out.append(
                {
                    "date": day.strftime("%Y-%m-%d"),
                    "label": day.strftime("%Y-%m-%d"),
                    "open": round(op, 4),
                    "high": round(max(op, cl) * 1.009, 4),
                    "low": round(min(op, cl) * 0.992, 4),
                    "close": round(cl, 4),
                    "volume": 2_000_000 + idx * 1000,
                    "is_closed": True,
                }
            )
            close = cl
            idx += 1
        day += timedelta(days=1)
    return out


SAMPLE_DSL = json.dumps(
    {
        "name_zh": "QP策略真实性烟测",
        "rebalance": "weekly",
        "top_n": 2,
        "weight_scheme": "equal",
        "filter": "close > sma_20",
        "order_by": "rank(ret_20d)",
    },
    ensure_ascii=False,
)


def test_qp011_runtime_health_is_real_child_process_probe():
    client = TestClient(app)
    response = client.get("/api/backtest/runtime-health", params={"force": True})
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is True
    assert body["status"] == "READY"
    assert body["dependencies"]["numpy"]["available"] is True
    assert body["dependencies"]["pandas"]["available"] is True
    assert body["probe_exit_code"] == 0
    assert "/Users/" not in json.dumps(body)


def test_qp011_runtime_probe_preserves_app_local_package_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path
):
    from backtest import runtime_health

    package_dir = tmp_path / "app_packages"
    package_dir.mkdir()
    (package_dir / "qp_runtime_probe_marker.py").write_text("VALUE = 'visible'\n", encoding="utf-8")
    monkeypatch.setattr(
        runtime_health.sys,
        "path",
        [str(package_dir), *runtime_health.sys.path],
    )

    env = runtime_health._clean_env()
    assert str(package_dir) in (env.get("PYTHONPATH") or "").split(os.pathsep)
    proc = subprocess.run(
        [
            *runtime_health._PROBE_ARGS,
            "import qp_runtime_probe_marker as m; print(m.VALUE)",
        ],
        cwd=tempfile.gettempdir(),
        env=env,
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "visible"


def test_qp011_single_backtest_has_real_costs_identity_and_fail_fast(monkeypatch):
    client = TestClient(app)
    bars = _bars(210)
    monkeypatch.setattr(
        "api.backtest.gateway.get_historical_bars",
        lambda symbol, period="1y", interval="1d", **kwargs: list(bars),
    )
    payload = {
        "symbol": "NVDA",
        "strategy_id": "ma_trend_cross",
        "period": "1y",
        "initial_capital": 100000.0,
        "commission": 7.5,
        "slippage_pct": 0.0009,
    }
    response = client.post("/api/backtest/run", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True
    assert body["result_id"].startswith("bt_")
    assert body["data_as_of"] == bars[-1]["date"]
    assert body["data_contract"]["historical_only"] is True
    assert body["data_contract"]["synthetic_results"] is False
    assert body["data_contract"]["bar_count"] == len(bars)
    assert body["data_contract"]["costs_applied"] is True
    assert body["workflow"]["next_stage"] == "OUT_OF_SAMPLE_VALIDATION"
    assert "final_equity" in body["metrics"]
    assert int(body["metrics"]["trade_count"]) >= 0
    availability = {item["factor_id"]: item for item in body["factor_availability"]}
    assert availability["price_ohlcv"]["available"] is True
    assert availability["price_ohlcv"]["used_in_result"] is True
    assert availability["price_ohlcv"]["data_as_of"] == bars[-1]["date"]
    stored_backtest = client.get(f"/api/backtest/results/{body['result_id']}")
    assert stored_backtest.status_code == 200, stored_backtest.text
    assert stored_backtest.json()["result_id"] == body["result_id"]
    assert stored_backtest.json()["metrics"] == body["metrics"]

    walk_forward = client.post(
        "/api/backtest/walk-forward",
        json={
            **payload,
            "period": "1y",
            "n_splits": 2,
        },
    )
    assert walk_forward.status_code == 200, walk_forward.text
    walk_forward_body = walk_forward.json()
    assert walk_forward_body["request"] == {
        **walk_forward_body["request"],
        "symbol": "NVDA",
        "strategy_id": "ma_trend_cross",
        "period": "1y",
        "interval": "1d",
        "n_splits": 2,
        "initial_capital": 100000.0,
        "commission": 7.5,
        "slippage_pct": 0.0009,
        "partial_tp_ratio": 0.5,
        "closed_bars_only": True,
        "data_as_of": bars[-1]["date"],
        "bar_count": len(bars),
    }
    assert walk_forward_body["summary"]["requested_splits"] == 2
    assert walk_forward_body["result_id"].startswith("wf_")
    assert walk_forward_body["summary"]["actual_folds"] == len(
        walk_forward_body["folds"]
    )
    walk_forward_availability = {
        item["factor_id"]: item for item in walk_forward_body["factor_availability"]
    }
    assert walk_forward_availability["price_ohlcv"]["available"] is True
    assert walk_forward_availability["price_ohlcv"]["used_in_result"] is True
    assert walk_forward_availability["price_ohlcv"]["data_as_of"] == bars[-1]["date"]
    stored_wf = client.get(
        f"/api/backtest/walk-forward/results/{walk_forward_body['result_id']}"
    )
    assert stored_wf.status_code == 200, stored_wf.text
    assert stored_wf.json()["result_id"] == walk_forward_body["result_id"]
    assert stored_wf.json()["folds"] == walk_forward_body["folds"]

    from backtest.runtime_health import BacktestRuntimeError

    def _broken_runtime():
        raise BacktestRuntimeError(
            {
                "status": "UNAVAILABLE",
                "ready": False,
                "missing_dependencies": ["numpy"],
                "message_zh": "回测运行环境缺少必要组件：numpy",
                "dependencies": {"numpy": {"available": False}},
            }
        )

    monkeypatch.setattr("api.backtest.ensure_backtest_runtime", _broken_runtime)
    broken = client.post("/api/backtest/run", json=payload)
    assert broken.status_code == 503
    assert broken.json()["detail"]["code"] == "BACKTEST_RUNTIME_UNAVAILABLE"
    assert "equity_curve" not in broken.json()


def test_qp022_refresh_artifacts_are_owner_scoped(monkeypatch):
    from api import backtest as backtest_api

    client = TestClient(app)
    bars = _bars(180)
    monkeypatch.setattr(
        "api.backtest.gateway.get_historical_bars",
        lambda symbol, period="1y", interval="1d", **kwargs: list(bars),
    )
    monkeypatch.setattr(
        backtest_api,
        "_private_owner_scope",
        lambda request: "owner-a:LOCAL_RESEARCH",
    )
    response = client.post(
        "/api/backtest/run",
        json={
            "symbol": "NVDA",
            "strategy_id": "ma_trend_cross",
            "period": "1y",
            "initial_capital": 100000.0,
            "commission": 1.0,
            "slippage_pct": 0.0005,
        },
    )
    assert response.status_code == 200, response.text
    result_id = response.json()["result_id"]
    assert client.get(f"/api/backtest/results/{result_id}").status_code == 200

    monkeypatch.setattr(
        backtest_api,
        "_private_owner_scope",
        lambda request: "owner-b:LOCAL_RESEARCH",
    )
    forbidden = client.get(f"/api/backtest/results/{result_id}")
    assert forbidden.status_code == 404
    assert forbidden.json()["detail"]["code"] == "RESULT_NOT_FOUND"


def test_qp011_qp022_multisymbol_backtest_and_oos_gate_are_result_driven():
    bars_map = {
        "NVDA": _bars(180, start=120.0, phase=0.1),
        "MSFT": _bars(180, start=410.0, phase=1.3),
        "AAPL": _bars(180, start=190.0, phase=2.5),
    }
    bench = _bars(180, start=500.0, phase=0.4)
    bt_payload = {
        "kind": "dsl_cross_section",
        "source_code": SAMPLE_DSL,
        "bars_by_symbol": bars_map,
        "benchmark_symbol": "QQQ",
        "benchmark_bars": bench,
        "warmup_bars": 25,
        "commission": 6.0,
        "initial_capital": 100000.0,
    }
    bt = execute_portfolio_backtest_request(bt_payload)
    assert bt["result_id"].startswith("pbt_")
    assert bt["execution_stage"] == "SIMULATED_BACKTEST"
    assert bt["data_contract"]["historical_only"] is False
    assert bt["data_contract"]["synthetic_results"] is True
    assert bt["data_contract"]["simulation_only"] is True
    assert bt["data_contract"]["input_sha256"]
    assert bt["data_as_of"] == max(b["date"] for b in bench)
    assert bt["metrics"]["total_fees"] >= 0
    assert bt["metrics"]["total_slippage"] >= 0
    assert bt["workflow"]["completed_stage"] == "SIMULATED_BACKTEST"
    assert bt["workflow"]["next_stage_allowed"] is False
    assert bt["trial_uid"] is None
    bt_availability = {item["factor_id"]: item for item in bt["factor_availability"]}
    assert bt_availability["price_ohlcv"]["available"] is True
    assert bt_availability["ret_20d"]["available"] is True
    assert bt_availability["ret_20d"]["data_as_of"] == bt["data_as_of"]

    evo_payload = dict(bt_payload)
    evo_payload.update({"search_method": "grid", "max_trials": 5, "holdout_top_k": 2})
    evo = execute_evolution_request(evo_payload, max_trials_cap=5)
    assert evo["result_id"].startswith("evo_")
    assert evo["execution_stage"] == "SIMULATED_EVOLUTION"
    assert evo["data_contract"]["historical_only"] is False
    assert evo["data_contract"]["synthetic_results"] is True
    assert evo["data_contract"]["simulation_only"] is True
    assert evo["workflow"]["next_stage_allowed"] is False
    assert evo["trial_governance"]["ledger_recorded"] is False
    assert evo["windows"]["in_sample"]["end"] < evo["windows"]["out_of_sample"]["start"]
    assert evo["windows"]["out_of_sample"]["end"] < evo["windows"]["holdout_blind"]["start"]
    assert {item["factor_id"] for item in evo["factor_availability"]} >= {
        "price_ohlcv",
        "ret_20d",
    }
    if evo["verdict"] == "REJECT":
        assert evo["workflow"]["next_stage_allowed"] is False
        assert "禁止" in evo["workflow"]["reason_zh"]


def test_qp011_research_verdict_does_not_reward_tiny_sample():
    verdict = build_backtest_research_verdict(
        {
            "trade_count": 3,
            "total_return_pct": 80.0,
            "sharpe_ratio": 6.0,
            "deflated_sharpe_pct": 99.0,
            "max_drawdown_pct": 3.0,
        },
        period="5y",
    )
    assert verdict["code"] == "INSUFFICIENT_EVIDENCE"
    assert "样本证据不足" in verdict["label_zh"]


def test_qp022_cost_universe_and_rebalance_parameters_change_real_results():
    bars_map = {
        "NVDA": _bars(190, start=120.0, phase=0.1),
        "MSFT": _bars(190, start=410.0, phase=1.3),
        "AAPL": _bars(190, start=190.0, phase=2.5),
    }
    prepared = prepare_portfolio_data(
        bars_map,
        benchmark_symbol="QQQ",
        benchmark_bars=_bars(190, start=500.0, phase=0.4),
    )

    def _run(*, cost: float, rebalance: str, top_n: int) -> Dict[str, Any]:
        return run_portfolio_backtest(
            kind="dsl_cross_section",
            source_code=SAMPLE_DSL,
            prepared=prepared,
            params={"rebalance": rebalance, "top_n": top_n},
            cost_multiplier=cost,
            warmup_bars=25,
        )

    weekly_one = _run(cost=1.0, rebalance="weekly", top_n=1)
    monthly_two = _run(cost=1.0, rebalance="monthly", top_n=2)
    stressed = _run(cost=2.0, rebalance="weekly", top_n=1)

    assert weekly_one["rebalance"] == "weekly"
    assert monthly_two["rebalance"] == "monthly"
    assert weekly_one["top_n"] == 1
    assert monthly_two["top_n"] == 2
    assert weekly_one["metrics"]["rebalance_count"] > monthly_two["metrics"]["rebalance_count"]
    assert weekly_one["metrics"]["total_fees"] != stressed["metrics"]["total_fees"]
    assert weekly_one["metrics"]["annual_turnover_pct"] != monthly_two["metrics"]["annual_turnover_pct"]


def test_qp022_invalid_evolution_never_produces_next_stage_result():
    payload = {
        "kind": "dsl_cross_section",
        "source_code": SAMPLE_DSL.replace("rank(ret_20d)", "rank(does_not_exist)"),
        "bars_by_symbol": {"NVDA": _bars(100)},
        "benchmark_symbol": "NVDA",
        "benchmark_bars": _bars(100),
        "warmup_bars": 20,
        "search_method": "grid",
        "max_trials": 3,
    }
    with pytest.raises(Exception):
        execute_evolution_request(payload, max_trials_cap=3)


def test_qp022_async_job_survives_reload_and_failure_has_no_result():
    manager = LocalJobManager(max_workers=1)
    try:
        async_payload = {
            "kind": "dsl_cross_section",
            "source_code": SAMPLE_DSL,
            "bars_by_symbol": {
                "NVDA": _bars(150, start=120.0, phase=0.1),
                "MSFT": _bars(150, start=410.0, phase=1.3),
                "AAPL": _bars(150, start=190.0, phase=2.5),
            },
            "benchmark_symbol": "QQQ",
            "benchmark_bars": _bars(150, start=500.0, phase=0.4),
            "warmup_bars": 25,
        }
        submitted = manager.submit_job(
            job_type="portfolio_backtest",
            payload=async_payload,
            idempotency_key="qp022-reload-test",
        )
        deadline = time.time() + 20
        record = manager.get_job(submitted["job_id"])
        while record["status"] in {"QUEUED", "RUNNING"} and time.time() < deadline:
            time.sleep(0.05)
            record = manager.get_job(submitted["job_id"])
        assert record["status"] == "SUCCEEDED", record
        first_result_id = record["result"]["result_id"]
        reloaded = manager.get_job(submitted["job_id"])
        assert reloaded["job_id"] == submitted["job_id"]
        assert reloaded["result"]["result_id"] == first_result_id
        assert reloaded["frozen_input_sha256"] == record["frozen_input_sha256"]

        failed_payload = {
            "kind": "dsl_cross_section",
            "source_code": SAMPLE_DSL.replace("rank(ret_20d)", "rank(missing_factor)"),
            "bars_by_symbol": {"NVDA": _bars(120)},
            "benchmark_symbol": "NVDA",
            "benchmark_bars": _bars(120),
            "warmup_bars": 20,
        }
        failed = manager.submit_job(
            job_type="strategy_evolution",
            payload=failed_payload,
            idempotency_key="qp022-failure-gate",
        )
        deadline = time.time() + 20
        failed_record = manager.get_job(failed["job_id"])
        while failed_record["status"] in {"QUEUED", "RUNNING"} and time.time() < deadline:
            time.sleep(0.05)
            failed_record = manager.get_job(failed["job_id"])
        assert failed_record["status"] == "FAILED", failed_record
        assert failed_record["result"] is None
        assert failed_record["error_code"]
        assert failed_record["validation_verdict"] != "PASS"
    finally:
        if manager._executor is not None:
            manager._executor.shutdown(wait=True)


def test_qp035_overnight_earnings_is_not_known_before_release():
    record = {
        "record_id": "earn-1",
        "entity_id": "NVDA",
        "dataset": "earnings",
        "period_end": "2026-04-30",
        "published_at": "2026-05-15T20:00:00Z",
        "available_at": "2026-05-15T20:03:00Z",
        "payload": {"revenue": 50.0},
    }
    assert latest_known_observations_as_of([record], "2026-05-15T19:59:00Z") == []
    assert len(latest_known_observations_as_of([record], "2026-05-15T20:04:00Z")) == 1


def test_qp035_timezone_boundary_cannot_leak_same_local_day():
    record = {
        "record_id": "earn-tz",
        "entity_id": "MSFT",
        "dataset": "earnings",
        "period_end": "2026-03-31",
        "published_at": "2026-04-30T20:05:00Z",
        "available_at": "2026-04-30T20:05:00Z",
        "payload": {"eps": 3.1},
    }
    assert latest_known_observations_as_of([record], "2026-05-01T03:59:00+08:00") == []
    assert len(latest_known_observations_as_of([record], "2026-05-01T04:05:00+08:00")) == 1


def test_qp035_late_filing_uses_publication_not_report_period():
    record = {
        "record_id": "late-10k",
        "entity_id": "AAA",
        "dataset": "financial_statement",
        "period_end": "2025-12-31",
        "published_at": "2026-03-31T21:00:00Z",
        "available_at": "2026-03-31T21:00:00Z",
        "payload": {"revenue": 100.0},
    }
    assert latest_known_observations_as_of([record], "2026-01-15T00:00:00Z") == []
    assert latest_known_observations_as_of([record], "2026-04-01T00:00:00Z")[0]["payload"]["revenue"] == 100.0


def test_qp035_later_revision_does_not_rewrite_old_research_view():
    base = {
        "record_id": "rev-1",
        "entity_id": "NVDA",
        "dataset": "financial_statement",
        "period_end": "2025-12-31",
        "logical_key": "revenue",
        "published_at": "2026-02-01T20:00:00Z",
        "available_at": "2026-02-01T20:00:00Z",
        "payload": {"revenue": 100.0},
    }
    revision = {
        **base,
        "record_id": "rev-2",
        "published_at": "2026-03-01T20:00:00Z",
        "available_at": "2026-03-01T20:00:00Z",
        "payload": {"revenue": 110.0},
    }
    feb = latest_known_observations_as_of([base, revision], "2026-02-15T00:00:00Z")
    mar = latest_known_observations_as_of([base, revision], "2026-03-02T00:00:00Z")
    assert feb[0]["payload"]["revenue"] == 100.0
    assert mar[0]["payload"]["revenue"] == 110.0


def test_qp035_holiday_gap_does_not_advance_knowledge_time():
    record = {
        "record_id": "holiday-1",
        "entity_id": "MSFT",
        "dataset": "company_event",
        "period_end": "2025-12-31",
        "published_at": "2026-01-02T15:00:00Z",
        "available_at": "2026-01-02T15:00:00Z",
        "payload": {"event": "guidance"},
    }
    assert latest_known_observations_as_of([record], "2025-12-31T23:59:59Z") == []


def test_qp035_index_membership_uses_as_of_replay():
    events = [
        {
            "record_id": "idx-1",
            "registry": "SP500",
            "symbol": "AAA",
            "action": "IN",
            "effective_at": "2025-12-19T00:00:00Z",
            "published_at": "2025-12-05T21:00:00Z",
        },
        {
            "record_id": "idx-2",
            "registry": "SP500",
            "symbol": "AAA",
            "action": "OUT",
            "effective_at": "2026-03-20T00:00:00Z",
            "published_at": "2026-03-06T21:00:00Z",
        },
    ]
    assert replay_registry_members_as_of(events, "2025-11-30T00:00:00Z") == {}
    assert replay_registry_members_as_of(events, "2026-01-01T00:00:00Z")["SP500"] == ["AAA"]
    assert replay_registry_members_as_of(events, "2026-04-01T00:00:00Z")["SP500"] == []


def test_qp035_industry_reclassification_applies_on_effective_date():
    records = [
        {
            "record_id": "ind-1",
            "entity_id": "AAA",
            "dataset": "industry",
            "period_end": "2026-Q1",
            "logical_key": "sector",
            "published_at": "2026-04-10T20:00:00Z",
            "available_at": "2026-04-10T20:00:00Z",
            "payload": {"sector": "Financials"},
        },
        {
            "record_id": "ind-2",
            "entity_id": "AAA",
            "dataset": "industry",
            "period_end": "2026-Q2",
            "logical_key": "sector",
            "published_at": "2026-07-10T20:00:00Z",
            "available_at": "2026-07-10T20:00:00Z",
            "payload": {"sector": "Technology"},
        },
    ]
    assert latest_known_observations_as_of(records, "2026-06-30T00:00:00Z")[-1]["payload"]["sector"] == "Financials"
    assert latest_known_observations_as_of(records, "2026-07-11T00:00:00Z")[-1]["payload"]["sector"] == "Technology"


def test_qp035_delisting_status_is_known_on_disclosure_only():
    events = [
        {
            "entity_id": "ZZZ",
            "effective_at": "2026-05-01T00:00:00Z",
            "published_at": "2026-04-30T21:00:00Z",
            "available_at": "2026-04-30T21:00:00Z",
            "status": "DELISTED",
        }
    ]
    assert latest_status_as_of(events, "2026-04-29T00:00:00Z", entity_id="ZZZ") is None
    status = latest_status_as_of(events, "2026-05-01T00:00:00Z", entity_id="ZZZ")
    assert status is not None and status["status"] == "DELISTED"


def test_qp035_missing_valuation_stays_missing_and_zero_stays_zero():
    records = [
        {
            "record_id": "val-null",
            "entity_id": "ETF",
            "dataset": "valuation",
            "period_end": "2026-01-01",
            "logical_key": "pe_ttm",
            "published_at": "2026-01-02T00:00:00Z",
            "available_at": "2026-01-02T00:00:00Z",
            "payload": {"pe_ttm": None},
        },
        {
            "record_id": "val-zero",
            "entity_id": "LOSSCO",
            "dataset": "valuation",
            "period_end": "2026-01-01",
            "logical_key": "pe_ttm",
            "published_at": "2026-01-02T00:00:00Z",
            "available_at": "2026-01-02T00:00:00Z",
            "payload": {"pe_ttm": 0.0},
        },
    ]
    visible = latest_known_observations_as_of(records, "2026-01-03T00:00:00Z")
    values = {item["entity_id"]: item["payload"]["pe_ttm"] for item in visible}
    assert values["ETF"] is None
    assert values["LOSSCO"] == 0.0
    assert preserve_missing_value(None) is None


def test_qp035_form4_and_13f_are_disclosure_events_not_orders():
    past = make_pit_intelligence_event(
        symbol="NVDA",
        event_type="SEC_FILING",
        title_zh="Form 4 披露",
        plain_summary_zh="内部人交易披露事件。",
        event_time_utc="2026-04-01T20:00:00Z",
        published_at_utc="2026-04-01T20:05:00Z",
        ingested_at_utc="2026-04-01T20:06:00Z",
        available_at_utc="2026-04-01T20:06:00Z",
    )
    future_13f = make_pit_intelligence_event(
        symbol="NVDA",
        event_type="SEC_FILING",
        title_zh="13F 披露",
        plain_summary_zh="机构持仓披露事件。",
        event_time_utc="2026-05-15T20:00:00Z",
        published_at_utc="2026-05-15T20:05:00Z",
        ingested_at_utc="2026-05-15T20:06:00Z",
        available_at_utc="2026-05-15T20:06:00Z",
    )
    visible = filter_events_as_of([past, future_13f], "2026-04-15T00:00:00Z")
    assert [item["event_id"] for item in visible] == [past["event_id"]]
    assert past["is_formal_signal"] is False
    assert "不是买入或卖出指令" in past["plain_disclaimer_zh"]


def test_qp035_macro_revision_uses_original_release_for_old_cutoff():
    first = {
        "record_id": "cpi-first",
        "entity_id": "US",
        "dataset": "macro_cpi",
        "period_end": "2026-03",
        "logical_key": "cpi_yoy",
        "published_at": "2026-04-30T12:30:00Z",
        "available_at": "2026-04-30T12:30:00Z",
        "payload": {"cpi_yoy": 2.4},
    }
    revision = {
        **first,
        "record_id": "cpi-revision",
        "published_at": "2026-06-30T12:30:00Z",
        "available_at": "2026-06-30T12:30:00Z",
        "payload": {"cpi_yoy": 2.6},
    }
    assert latest_known_observations_as_of([first, revision], "2026-05-01T00:00:00Z")[0]["payload"]["cpi_yoy"] == 2.4
    assert latest_known_observations_as_of([first, revision], "2026-07-01T00:00:00Z")[0]["payload"]["cpi_yoy"] == 2.6


def test_qp035_future_leakage_audit_and_determinism_guard():
    record = {
        "record_id": "future-1",
        "entity_id": "NVDA",
        "dataset": "financial_statement",
        "period_end": "2026-03-31",
        "published_at": "2026-05-01T20:00:00Z",
        "available_at": "2026-05-01T20:00:00Z",
        "payload": {"revenue": 1.0},
    }
    assert len(future_leakage_records([record], "2026-04-01T00:00:00Z")) == 1
    with pytest.raises(PointInTimeError):
        assert_no_future_leakage([record], "2026-04-01T00:00:00Z")
    first = latest_known_observations_as_of([record], "2026-05-02T00:00:00Z")
    second = latest_known_observations_as_of([record], "2026-05-02T00:00:00Z")
    assert first == second


def test_qp035_fixed_time_release_gate_blocks_shadow_publication(monkeypatch):
    gate = evaluate_pit_release_gate()
    repeated_gate = evaluate_pit_release_gate()
    assert gate["allowed"] is True
    assert gate["cases_total"] >= 12
    assert gate["cases_passed"] == gate["cases_total"]
    assert gate["failed_cases"] == []
    assert gate["evidence_sha256"] == repeated_gate["evidence_sha256"]

    from engine.deployments import deployment_runner

    monkeypatch.setattr(
        deployment_runner,
        "assert_pit_release_allowed",
        lambda: (_ for _ in ()).throw(
            ValueError("PIT 发布门禁拦截：未来数据用例失败（MACRO_REVISION），禁止发布至影子盘。")
        ),
    )
    with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
        deployment_runner.create_deployment(
            {
                "version_id": 1,
                "mode": "VIRTUAL_PAPER",
                "visibility": "PRIVATE",
            }
        )


def test_qp035_gate_also_blocks_resume_and_incremental_shadow_execution(monkeypatch):
    from engine.deployments import deployment_runner

    database.init_db()
    db = database.SessionLocal()
    try:
        version = EngineStrategyVersion(
            template_id="qp035_gate_fixture",
            version_tag=f"QP035-{time.time_ns()}",
            name_zh="QP-035 发布门禁测试策略",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash=f"qp035-gate-{time.time_ns()}",
            source_code_snapshot='{"order_by":"rank(ret_20d)","top_n":2}',
            params_json="{}",
            verdict="PASS",
            lifecycle_status="PAPER",
            is_archived=False,
        )
        db.add(version)
        db.flush()
        deployment = EngineDeployment(
            name_zh="QP-035 发布门禁测试影子盘",
            version_id=version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            initial_capital=100000.0,
            cash=100000.0,
            current_equity=100000.0,
            peak_equity=100000.0,
            max_drawdown_pct=0.0,
            max_allowed_dd_pct=15.0,
            status="DATA_BLOCKED",
            guardian_state="HEALTHY",
        )
        db.add(deployment)
        db.commit()
        version_id = int(version.id)
        deployment_id = int(deployment.id)
    finally:
        db.close()

    monkeypatch.setattr(
        deployment_runner,
        "assert_pit_release_allowed",
        lambda: (_ for _ in ()).throw(ValueError("PIT 发布门禁拦截：固定时点失败")),
    )
    try:
        with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
            deployment_runner.update_deployment(deployment_id, {"status": "RUNNING"})
        with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
            deployment_runner.step_deployment(
                deployment_id,
                bars_by_symbol={"AAPL": _bars(80, start=190.0)},
                benchmark_bars=_bars(80, start=500.0),
            )

        db = database.SessionLocal()
        try:
            stored = db.query(EngineDeployment).filter_by(id=deployment_id).one()
            assert stored.status == "DATA_BLOCKED"
            assert db.query(EngineFormalSignal).filter_by(deployment_id=deployment_id).count() == 0
            assert db.query(EngineVirtualOrder).filter_by(deployment_id=deployment_id).count() == 0
        finally:
            db.close()
    finally:
        db = database.SessionLocal()
        try:
            db.query(EngineFormalSignal).filter_by(deployment_id=deployment_id).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualOrder).filter_by(deployment_id=deployment_id).delete(
                synchronize_session=False
            )
            db.query(EngineDeployment).filter_by(id=deployment_id).delete(
                synchronize_session=False
            )
            db.query(EngineStrategyVersion).filter_by(id=version_id).delete(
                synchronize_session=False
            )
            db.commit()
        finally:
            db.close()


def test_qp035_gate_blocks_legacy_shadow_create_resume_step_and_promotion(monkeypatch):
    from models.shadow import ShadowSession, ShadowTrade
    from models.strategy_registry import StrategyVersion
    from strategy_lab.registry import get_or_create_strategy_version, promote_version_to_shadow
    from trading import shadow_engine

    database.ensure_shadow_tables()
    database.ensure_strategy_tables()
    session = shadow_engine.create_shadow_session(
        {
            "name": "QP-035 旧影子盘门禁测试",
            "symbol": "AAPL",
            "strategy_id": "ma_trend_cross",
            "interval": "1d",
        }
    )
    session_id = int(session["id"])
    version = get_or_create_strategy_version(
        "ma_trend_cross",
        params={"fast_period": 9 + time.time_ns() % 7, "slow_period": 31},
        timeframe="1d",
        target_symbol="AAPL",
    )
    version_id = int(version["id"])
    db = database.SessionLocal()
    try:
        version_row = db.query(StrategyVersion).filter_by(id=version_id).one()
        version_row.lifecycle_state = "VALIDATED"
        db.commit()
        shadow_before = db.query(ShadowSession).count()
        trade_before = db.query(ShadowTrade).filter_by(session_id=session_id).count()
    finally:
        db.close()

    def deny_release():
        raise ValueError("PIT 发布门禁拦截：未来数据用例失败（LEGACY_SHADOW）")

    with monkeypatch.context() as patch:
        patch.setattr(shadow_engine, "assert_pit_release_allowed", deny_release)
        with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
            shadow_engine.create_shadow_session(
                {
                    "name": "QP-035 禁止新建旧影子盘",
                    "symbol": "MSFT",
                    "strategy_id": "chanlun_structure",
                }
            )
        with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
            shadow_engine.update_shadow_session_status(session_id, "RUNNING")
        with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
            shadow_engine.step_shadow_session(session_id, bars_override=_bars(80))
        with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
            shadow_engine.step_all_running_shadow_sessions()
        with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
            promote_version_to_shadow(version_id, symbol="AAPL")

    db = database.SessionLocal()
    try:
        assert db.query(ShadowSession).count() == shadow_before
        assert db.query(ShadowTrade).filter_by(session_id=session_id).count() == trade_before
        stored_version = db.query(StrategyVersion).filter_by(id=version_id).one()
        assert stored_version.linked_shadow_session_id is None
        stored_session = db.query(ShadowSession).filter_by(id=session_id).one()
        assert stored_session.status == "RUNNING"
    finally:
        db.close()

    db = database.SessionLocal()
    try:
        db.query(ShadowTrade).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(ShadowSession).filter_by(id=session_id).delete(synchronize_session=False)
        db.query(StrategyVersion).filter_by(id=version_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_qp022_unsupported_backtest_period_returns_http_400():
    client = TestClient(app)
    for path in ("/api/backtest/run", "/api/backtest/walk-forward"):
        response = client.post(path, json={"symbol": "AAPL", "period": "6m"})
        assert response.status_code == 400
        assert response.json()["detail"]["code"] == "INVALID_PERIOD"


def test_qp035_gate_blocks_copilot_before_strategy_version_creation(monkeypatch):
    from engine import ai_strategy_copilot

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        before = db.query(EngineStrategyVersion).count()
    finally:
        db.close()

    def deny_release():
        raise ValueError("PIT 发布门禁拦截：未来数据用例失败（COPILOT）")

    monkeypatch.setattr(ai_strategy_copilot, "assert_pit_release_allowed", deny_release)
    with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
        ai_strategy_copilot.deploy_copilot_draft_to_shadow(
            {
                "name_zh": "QP-035 Copilot 发布门禁测试",
                "source_code": SAMPLE_DSL,
            }
        )

    db = database.SessionLocal()
    try:
        assert db.query(EngineStrategyVersion).count() == before
    finally:
        db.close()


def test_qp035_gate_blocks_graduation_live_approval_arena_and_fleet_seed(monkeypatch):
    from api import engine as engine_api
    from config import settings
    from engine import autopilot
    from strategy_lab import registry
    from trading import shadow_engine

    def deny_release():
        raise ValueError("PIT 发布门禁拦截：未来数据用例失败（QP035_EXTRA_PATHS）")

    monkeypatch.setattr(shadow_engine, "assert_pit_release_allowed", deny_release)
    with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
        shadow_engine.update_shadow_session_status(1, "GRADUATED")

    monkeypatch.setattr(registry, "assert_pit_release_allowed", deny_release)
    with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
        registry.approve_strategy_version_for_live(1, approved_by="QP035")

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        versions_before = db.query(EngineStrategyVersion).count()
        deployments_before = db.query(EngineDeployment).count()
    finally:
        db.close()
    monkeypatch.setattr(autopilot, "assert_pit_release_allowed", deny_release)
    with pytest.raises(ValueError, match="PIT 发布门禁拦截"):
        autopilot.ensure_default_shadow_fleet()
    db = database.SessionLocal()
    try:
        assert db.query(EngineStrategyVersion).count() == versions_before
        assert db.query(EngineDeployment).count() == deployments_before
    finally:
        db.close()

    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "qp035-test-secret")
    monkeypatch.setattr(engine_api, "run_arena_governance_cycle", lambda **_: deny_release())
    client = TestClient(app)
    response = client.post(
        "/api/engine/shadow-arena/governance-cycle",
        headers={
            "X-QuantPilot-Service-Secret": "qp035-test-secret",
            "X-QuantPilot-User-Role": "admin",
        },
        json={"dry_run": True},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "ARENA_GOVERNANCE_DENIED"
    assert "PIT 发布门禁拦截" in response.json()["detail"]["message"]


def test_qp035_fundamentals_without_verifiable_knowledge_time_are_excluded():
    snapshot = {
        "symbol": "NVDA",
        "market": "us_equity",
        "pe_ttm": 40.0,
        "market_cap": 3_000_000_000_000.0,
        "provenance": {"source": "unknown_cached_snapshot"},
    }
    guarded = apply_fundamentals_pit_guard(snapshot, as_of_utc="2026-04-01T00:00:00Z")
    assert guarded is not None
    assert guarded["pit_filtered"] is True
    assert guarded["pe_ttm"] is None
    assert guarded["market_cap"] is None


def test_qp035_factor_availability_separates_real_coverage_from_missing_pit_data():
    bars_map = {
        "NVDA": _bars(180, start=120.0, phase=0.1),
        "MSFT": _bars(180, start=410.0, phase=1.3),
        "AAPL": _bars(180, start=190.0, phase=2.5),
        "SPY": _bars(180, start=500.0, phase=0.4),
    }
    prepared = prepare_portfolio_data(
        bars_map,
        benchmark_symbol="SPY",
        benchmark_bars=bars_map["SPY"],
    )
    report = evaluate_factors_cross_section(
        prepared,
        factor_ids=["ret_20d", "pe_ratio"],
        primary_horizon=5,
    )
    availability = {item["factor_id"]: item for item in report["factor_availability"]}
    momentum = availability["ret_20d"]
    assert momentum["available"] is True
    assert momentum["used_in_result"] is True
    assert momentum["data_as_of"] == report["end_date"]
    assert momentum["sample_start"] is not None
    assert momentum["sample_end"] == report["end_date"]
    assert momentum["observations"] > 0

    pit = availability["pe_ratio"]
    assert pit["available"] is False
    assert pit["used_in_result"] is False
    assert pit["sample_start"] is None
    assert pit["sample_end"] is None
    assert pit["observations"] == 0
    assert pit["coverage_pct"] is None
    assert "未用" in pit["reason_zh"] or "未提供" in pit["reason_zh"]


def test_qp035_missing_optional_factor_is_not_reported_as_zero_success():
    bars = _bars(120, start=100.0)
    items = build_strategy_factor_availability(
        "crypto_funding_liquidity",
        bars,
        data_as_of=bars[-1]["date"],
    )
    by_id = {item["factor_id"]: item for item in items}
    funding = by_id["funding_rate"]
    assert funding["available"] is False
    assert funding["used_in_result"] is False
    assert funding["observations"] == 0
    assert funding["sample_start"] is None
    assert funding["sample_end"] is None
    assert funding["data_as_of"] == bars[-1]["date"]
    assert funding["coverage_pct"] is None
    assert "不可得" in funding["reason_zh"]


def test_qp035_sparse_factor_panel_is_available_but_not_used():
    panels = {
        "AAA": pd.DataFrame(
            {"ret_20d": [0.01, None]},
            index=["2026-01-02", "2026-01-05"],
        ),
        "BBB": pd.DataFrame(
            {"ret_20d": [None, 0.02]},
            index=["2026-01-02", "2026-01-05"],
        ),
    }
    items = build_panel_factor_availability(
        panels,
        ["ret_20d"],
        all_dates=["2026-01-02", "2026-01-05"],
        data_as_of="2026-01-05",
        minimum_cross_section=2,
    )
    item = items[0]
    assert item["available"] is True
    assert item["used_in_result"] is False
    assert item["sample_start"] == "2026-01-02"
    assert item["sample_end"] == "2026-01-05"
    assert item["observations"] == 2
    assert item["coverage_pct"] == 50.0
    assert "没有一个截面" in item["reason_zh"]
