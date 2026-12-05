"""Executable point-in-time release gate for shadow-strategy publication (QP-035).

The gate deliberately uses the same production PIT functions as the research
path. A deployment must not be published when any fixed-time case fails.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List

from data_gateway.as_of_contract import (
    PointInTimeError,
    assert_no_future_leakage,
    future_leakage_records,
    latest_known_observations_as_of,
    latest_status_as_of,
    preserve_missing_value,
    replay_registry_members_as_of,
)
from intelligence.anomaly_radar import filter_events_as_of, make_pit_intelligence_event

PIT_RELEASE_GATE_VERSION = "QP035_PIT_RELEASE_V1"


def _require(condition: bool, detail: str) -> None:
    if not condition:
        raise ValueError(detail)


def _overnight_earnings() -> None:
    record = {
        "record_id": "earn-1",
        "entity_id": "NVDA",
        "dataset": "earnings",
        "period_end": "2026-04-30",
        "published_at": "2026-05-15T20:00:00Z",
        "available_at": "2026-05-15T20:03:00Z",
        "payload": {"revenue": 50.0},
    }
    _require(
        latest_known_observations_as_of([record], "2026-05-15T19:59:00Z") == [],
        "隔夜财报在可用时刻前泄露",
    )
    _require(
        len(latest_known_observations_as_of([record], "2026-05-15T20:04:00Z")) == 1,
        "隔夜财报在可用时刻后仍不可见",
    )


def _timezone_boundary() -> None:
    record = {
        "record_id": "earn-tz",
        "entity_id": "MSFT",
        "dataset": "earnings",
        "period_end": "2026-03-31",
        "published_at": "2026-04-30T20:05:00Z",
        "available_at": "2026-04-30T20:05:00Z",
        "payload": {"eps": 3.1},
    }
    _require(
        latest_known_observations_as_of([record], "2026-05-01T03:59:00+08:00") == [],
        "本地日期边界泄露隔夜事件",
    )
    _require(
        len(latest_known_observations_as_of([record], "2026-05-01T04:05:00+08:00")) == 1,
        "本地日期边界未释放已公开事件",
    )


def _late_filing() -> None:
    record = {
        "record_id": "late-10k",
        "entity_id": "AAA",
        "dataset": "financial_statement",
        "period_end": "2025-12-31",
        "published_at": "2026-03-31T21:00:00Z",
        "available_at": "2026-03-31T21:00:00Z",
        "payload": {"revenue": 100.0},
    }
    _require(
        latest_known_observations_as_of([record], "2026-01-15T00:00:00Z") == [],
        "迟报财报按报告期提前泄露",
    )


def _revision() -> None:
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
    _require(feb[0]["payload"]["revenue"] == 100.0, "旧时点被后续修订值覆盖")
    _require(mar[0]["payload"]["revenue"] == 110.0, "修订发布后未采用新值")


def _holiday_gap() -> None:
    record = {
        "record_id": "holiday-1",
        "entity_id": "MSFT",
        "dataset": "company_event",
        "period_end": "2025-12-31",
        "published_at": "2026-01-02T15:00:00Z",
        "available_at": "2026-01-02T15:00:00Z",
        "payload": {"event": "guidance"},
    }
    _require(
        latest_known_observations_as_of([record], "2025-12-31T23:59:59Z") == [],
        "节假日间隔被错误推进为可知时间",
    )


def _index_membership() -> None:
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
    _require(replay_registry_members_as_of(events, "2025-11-30T00:00:00Z") == {}, "指数未来成员泄露")
    _require(
        replay_registry_members_as_of(events, "2026-01-01T00:00:00Z")["SP500"] == ["AAA"],
        "指数历史成员回放错误",
    )
    _require(replay_registry_members_as_of(events, "2026-04-01T00:00:00Z")["SP500"] == [], "指数移除回放错误")


def _industry_change() -> None:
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
    _require(
        latest_known_observations_as_of(records, "2026-06-30T00:00:00Z")[-1]["payload"]["sector"]
        == "Financials",
        "历史行业归属被未来重分类覆盖",
    )


def _delisting() -> None:
    events = [
        {
            "entity_id": "ZZZ",
            "effective_at": "2026-05-01T00:00:00Z",
            "published_at": "2026-04-30T21:00:00Z",
            "available_at": "2026-04-30T21:00:00Z",
            "status": "DELISTED",
        }
    ]
    _require(latest_status_as_of(events, "2026-04-29T00:00:00Z", entity_id="ZZZ") is None, "退市状态提前泄露")
    status = latest_status_as_of(events, "2026-05-01T00:00:00Z", entity_id="ZZZ")
    _require(status is not None and status["status"] == "DELISTED", "退市公开后状态不可见")


def _missing_valuation() -> None:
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
    _require(values["ETF"] is None and values["LOSSCO"] == 0.0, "缺失估值与真实零值混淆")
    _require(preserve_missing_value(None) is None, "缺失值被补成非空值")


def _sec_disclosures() -> None:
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
    _require([item["event_id"] for item in visible] == [past["event_id"]], "Form 4/13F 披露时点泄露")
    _require(past["is_formal_signal"] is False, "披露事件被误标为正式交易信号")


def _macro_revision() -> None:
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
    _require(
        latest_known_observations_as_of([first, revision], "2026-05-01T00:00:00Z")[0]["payload"][
            "cpi_yoy"
        ]
        == 2.4,
        "宏观历史时点使用最新修订值",
    )


def _future_audit_and_determinism() -> None:
    record = {
        "record_id": "future-1",
        "entity_id": "NVDA",
        "dataset": "financial_statement",
        "period_end": "2026-03-31",
        "published_at": "2026-05-01T20:00:00Z",
        "available_at": "2026-05-01T20:00:00Z",
        "payload": {"revenue": 1.0},
    }
    _require(
        len(future_leakage_records([record], "2026-04-01T00:00:00Z")) == 1,
        "未来记录审计未捕获泄露",
    )
    try:
        assert_no_future_leakage([record], "2026-04-01T00:00:00Z")
    except PointInTimeError:
        pass
    else:
        raise ValueError("未来泄露断言未拒绝")
    first = latest_known_observations_as_of([record], "2026-05-02T00:00:00Z")
    second = latest_known_observations_as_of([record], "2026-05-02T00:00:00Z")
    _require(first == second, "同一固定输入的历史时点结果不确定")


_CASES: tuple[tuple[str, Callable[[], None]], ...] = (
    ("OVERNIGHT_EARNINGS", _overnight_earnings),
    ("TIMEZONE_BOUNDARY", _timezone_boundary),
    ("LATE_FILING", _late_filing),
    ("LATER_REVISION", _revision),
    ("HOLIDAY_GAP", _holiday_gap),
    ("INDEX_MEMBERSHIP", _index_membership),
    ("INDUSTRY_CHANGE", _industry_change),
    ("DELISTING", _delisting),
    ("MISSING_VALUATION", _missing_valuation),
    ("FORM4_13F_DISCLOSURE", _sec_disclosures),
    ("MACRO_REVISION", _macro_revision),
    ("FUTURE_AUDIT_DETERMINISM", _future_audit_and_determinism),
)


def evaluate_pit_release_gate() -> Dict[str, Any]:
    """Execute all fixed-time PIT cases; any failure blocks shadow publication."""
    outcomes: List[Dict[str, Any]] = []
    for name, case in _CASES:
        try:
            case()
        except Exception as exc:
            outcomes.append(
                {
                    "case": name,
                    "passed": False,
                    "failure_zh": f"{type(exc).__name__}: {exc}",
                }
            )
        else:
            outcomes.append({"case": name, "passed": True, "failure_zh": None})
    failed = [item["case"] for item in outcomes if not item["passed"]]
    body = {
        "gate_version": PIT_RELEASE_GATE_VERSION,
        "allowed": not failed,
        "cases_total": len(outcomes),
        "cases_passed": len(outcomes) - len(failed),
        "failed_cases": failed,
        "cases": outcomes,
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    deterministic_evidence = {
        "gate_version": body["gate_version"],
        "allowed": body["allowed"],
        "cases_total": body["cases_total"],
        "cases_passed": body["cases_passed"],
        "failed_cases": body["failed_cases"],
        "cases": body["cases"],
    }
    body["evidence_sha256"] = hashlib.sha256(
        json.dumps(
            deterministic_evidence,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    return body


def assert_pit_release_allowed() -> Dict[str, Any]:
    """Raise when any future-data case fails, preventing publication to shadow."""
    gate = evaluate_pit_release_gate()
    if not gate["allowed"]:
        names = ", ".join(str(name) for name in gate.get("failed_cases") or [])
        raise ValueError(f"PIT 发布门禁拦截：未来数据用例失败（{names}），禁止发布至影子盘。")
    return gate
