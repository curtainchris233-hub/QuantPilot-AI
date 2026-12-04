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

import pytest
from fastapi.testclient import TestClient

from api.backtest import build_backtest_research_verdict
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
from engine.portfolio_runner import (
    execute_evolution_request,
    execute_portfolio_backtest_request,
)
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from intelligence.anomaly_radar import filter_events_as_of, make_pit_intelligence_event
from jobs.runner import LocalJobManager
from main import app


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
    assert bt["execution_stage"] == "HISTORICAL_BACKTEST"
    assert bt["data_contract"]["historical_only"] is True
    assert bt["data_contract"]["input_sha256"]
    assert bt["data_as_of"] == max(b["date"] for b in bench)
    assert bt["metrics"]["total_fees"] >= 0
    assert bt["metrics"]["total_slippage"] >= 0
    assert bt["workflow"]["completed_stage"] == "HISTORICAL_BACKTEST"
    assert bt["workflow"]["next_stage_allowed"] is bool(bt["trades"])

    evo_payload = dict(bt_payload)
    evo_payload.update({"search_method": "grid", "max_trials": 5, "holdout_top_k": 2})
    evo = execute_evolution_request(evo_payload, max_trials_cap=5)
    assert evo["result_id"].startswith("evo_")
    assert evo["execution_stage"] == "OUT_OF_SAMPLE_VALIDATION"
    assert evo["windows"]["in_sample"]["end"] < evo["windows"]["out_of_sample"]["start"]
    assert evo["windows"]["out_of_sample"]["end"] < evo["windows"]["holdout_blind"]["start"]
    expected_allowed = (
        str(evo["verdict"]).upper() != "REJECT"
        and bool((evo.get("champion") or {}).get("holdout_metrics"))
    )
    assert evo["workflow"]["next_stage_allowed"] is expected_allowed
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
