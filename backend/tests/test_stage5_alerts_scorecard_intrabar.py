"""Stage 5 Automated Verification Suite — Manual §7.1–7.3 & §11.2 Fixtures (A03, A04, A05, A09, A10).

Covers:
- A03: Same-bar dual-touch without lower-TF evidence -> 1-bar pure direction HIT,
       factual_order=="UNKNOWN" ("先后不明"), conservative backtest STOP_FIRST at raw 98 + slippage/fee.
- A04: Lower-TF disambiguation (valid target-first & stop-first) + strict fail-closed rejection
       on mismatched source_id/symbol/adjustment, duplicate minute, missing final minute,
       and same-minute dual touch, without mutating frozen judgment fields.
- A05: Chronological gap-open fills (LONG gap-down [95,97,93,96] fills at 95 NOT 98;
       gap-up past target fills at open even if low later hits stop; symmetric SHORT) +
       unfilled pending plan & invalidated-before-entry receive ZERO fake fill/PnL.
- A09: Read-side GET /api/trend/watchlist/summary emits 0 alerts & writes 0 rows; closed-bars-only
       filtering; deterministic dedupe_key at-most-once across refresh/restart/replay;
       explicit independent OPPORTUNITY_INVALIDATED terminal event; stale payload cannot reopen
       terminal state; genuine second trigger after deactivation emits fresh alert; idempotent webhook;
       additive SQLite migration for missing dedupe_key column.
- A10: Extended direction scorecard preserving legacy 12-bar hit/hit_rate semantics while adding
       1/3/5/12-bar pure direction (strictly post-freeze, exact ties separate, NEUTRAL excluded from
       directional denominator, missing-bar gap NEVER shifts bar #6 into slot #5), 1-5 trading-day
       calendar-close outcomes (including weekend publish -> day 1 = next regular trading day),
       plan trigger rate & post-trigger net expectancy, multi-TF & always-bullish/buy-and-hold
       benchmarks, source_kind provenance, and strict evaluation idempotency.
"""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import inspect as sa_inspect, text as sa_text

from backtest.execution_model import (
    ExecutionDiagnosticsTracker,
    compute_leg_execution,
    resolve_intrabar_stop_and_target,
    resolve_market_execution_spec,
)
from config import settings
import database
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from intelligence.workbench_service import WATCHLIST_ROW_KEY, replace_watchlist
from main import app
from models.direction_scorecard import DirectionScorecardEntry
from models.setting import AppSetting
from models.trend import TrendAlertEvent, TrendMonitorState
from trend import monitor as trend_monitor
from trend.direction_scorecard import (
    ensure_scorecard_tables,
    evaluate_direction_scorecard,
    freeze_direction_judgment,
    get_direction_judgment,
    get_direction_scorecard,
)
from trend.planner import evaluate_replay_outcome


@pytest.fixture()
def isolated_stage5_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Bind an isolated throwaway SQLite DB per test."""
    old_url = str(database.engine.url)
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "stage5_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")

    db_file = tmp_path / "stage5.sqlite3"
    database.rebind_database_engine(f"sqlite:///{db_file.as_posix()}")
    database.init_db()
    database.ensure_intelligence_tables()
    database.ensure_trend_tables()
    trend_monitor._ensure_trend_alert_schema()
    ensure_scorecard_tables()
    gateway.cache.invalidate_prefix("trend_")

    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        database.rebind_database_engine(old_url)


def _trading_dates_us(start: date, count: int) -> List[str]:
    """Generate consecutive NYSE trading days starting strictly AFTER `start`."""
    from services.market_calendar import next_session

    out: List[str] = []
    cur = start
    for _ in range(count):
        nxt = next_session("US", cur, inclusive=False)
        assert nxt is not None
        out.append(nxt.isoformat())
        cur = nxt
    return out


def _make_wave_bars(
    pivots: List[tuple[int, float]],
    start_date: date = date(2025, 1, 2),
) -> List[Dict[str, Any]]:
    total = pivots[-1][0] + 1
    dates: List[str] = []
    cur = start_date
    while len(dates) < total:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur += timedelta(days=1)

    closes = [0.0] * total
    for (i0, p0), (i1, p1) in zip(pivots[:-1], pivots[1:]):
        span = max(1, i1 - i0)
        for k in range(span + 1):
            closes[i0 + k] = p0 + (p1 - p0) * (k / span)

    bars: List[Dict[str, Any]] = []
    for idx, c in enumerate(closes):
        prev_c = closes[idx - 1] if idx > 0 else c
        o = prev_c + (c - prev_c) * 0.25
        spread = max(0.8, c * 0.012)
        h = max(o, c) + spread * 0.55
        l = min(o, c) - spread * 0.55
        bars.append(
            {
                "time": dates[idx],
                "label": dates[idx],
                "date": dates[idx],
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(l, 4),
                "close": round(c, 4),
                "volume": 2_000_000.0 + (idx % 7) * 150_000.0,
                "closed": True,
                "is_closed": True,
            }
        )
    return bars


# ===========================================================================
# A03: Same-bar dual-touch without lower-TF -> 3 simultaneous conclusions
# ===========================================================================
def test_a03_same_bar_dual_touch_three_simultaneous_conclusions(isolated_stage5_db: TestClient):
    """Manual §11.2 A03: LONG anchor=100, stop=98, target=104, ambiguous_ohlc=[100,105,97,103], no lower-TF."""
    # 1. Execution model direct verification
    res = resolve_intrabar_stop_and_target(
        open_price=100.0,
        high_price=105.0,
        low_price=97.0,
        close_price=103.0,
        stop_price=98.0,
        target_price=104.0,
        side="LONG",
        lower_tf_bars=None,
    )
    assert res["factual_order"] == "UNKNOWN"
    assert res["factual_order_zh"] == "先后不明"
    assert res["ambiguous_bar"] is True
    assert res["outcome"] == "STOP_FIRST"
    assert res["resolution_rule"] == "CONSERVATIVE_STOP_FIRST"
    assert res["raw_fill_price"] == pytest.approx(98.0)
    assert res["lower_tf_evidence_valid"] is False

    # Slippage & fee applied separately on top of raw stop price 98.0
    spec_us = resolve_market_execution_spec("NVDA")
    sell_leg = compute_leg_execution(
        side="SELL",
        desired_qty=100.0,
        raw_exec_price=float(res["raw_fill_price"]),
        bar_volume=10_000_000.0,
        spec=spec_us,
        realistic_costs=True,
    )
    assert sell_leg["fill_price"] < 98.0
    assert sell_leg["fee"] > 0.0
    assert sell_leg["slippage_cost"] > 0.0

    tracker = ExecutionDiagnosticsTracker()
    tracker.record_intrabar_resolution(res)
    diag = tracker.to_dict()
    assert diag["ambiguous_bars_count"] == 1
    assert diag["disambiguated_bars_count"] == 0
    assert diag["lower_tf_evidence_used"] is False

    # 2. Scorecard verification: all 3 A03 conclusions simultaneously on the frozen judgment
    frz = freeze_direction_judgment(
        symbol="NVDA",
        timeframe="1d",
        direction="UP",
        anchor_price=100.0,
        stop_price=98.0,
        target_price=104.0,
        published_at_utc="2026-10-05T20:00:00Z",
        source_kind="FORWARD_PAPER",
    )
    jid = frz["judgment_id"]
    bar_next = {
        "date": "2026-10-06",
        "open": 100.0,
        "high": 105.0,
        "low": 97.0,
        "close": 103.0,
        "volume": 5_000_000.0,
        "closed": True,
    }
    ev = evaluate_direction_scorecard(judgment_id=jid, bars_override=[bar_next])
    assert ev["evaluated_count"] == 1
    item = ev["items"][0]

    # Conclusion 1: 1-bar pure direction UP is HIT (103 > 100)
    h1 = item["horizon_outcomes"]["1"]
    assert h1["status"] == "MATURED"
    assert h1["outcome"] == "HIT"
    assert h1["hit"] is True
    assert h1["signed_return_pct"] == pytest.approx(3.0)

    # Conclusion 2: Factual order is UNKNOWN ("先后不明")
    po = item["plan_outcome"]
    assert po["factual_order"] == "UNKNOWN"
    assert po["factual_order_zh"] == "先后不明"
    assert po["ambiguous_bar"] is True

    # Conclusion 3: Conservative backtest stops at raw 98.0 and deducts slippage/fee
    assert po["exit_outcome"] == "STOP_FIRST"
    assert po["resolution_rule"] == "CONSERVATIVE_STOP_FIRST"
    assert po["raw_exit_price"] == pytest.approx(98.0)
    assert po["gross_return_pct"] == pytest.approx(-2.0)
    assert po["round_trip_cost_pct"] > 0.0
    assert po["net_return_pct"] < po["gross_return_pct"]

    # 3. Planner replay verification uses resolve_intrabar_stop_and_target + cost deduction
    plan = {
        "symbol": "NVDA",
        "direction": "LONG",
        "entry_zone": [99.5, 100.5],
        "stop_loss": 98.0,
        "target_1": 104.0,
        "target_2": 108.0,
    }
    replay = evaluate_replay_outcome(plan, {"close": 100.0}, [bar_next])
    assert replay["status"] == "HIT_STOP_LOSS"
    assert replay["factual_order"] == "UNKNOWN"
    assert replay["ambiguous_bar"] is True
    assert replay["resolution_rule"] == "CONSERVATIVE_STOP_FIRST"
    assert replay["exit_fill_price"] == pytest.approx(98.0)
    assert replay["round_trip_cost_pct"] > 0.0
    assert replay["net_return_pct"] < replay["gross_return_pct"]


# ===========================================================================
# A04: Lower-TF Disambiguation + Strict Validation Failures + Immutability
# ===========================================================================
def test_a04_lower_tf_disambiguation_and_strict_evidence_rejection(isolated_stage5_db: TestClient):
    """Manual §11.2 A04: valid matching lower-TF disambiguates; bad evidence reverts to UNKNOWN."""
    # Parent bar: ambiguous_ohlc = [100, 105, 97, 103], LONG stop=98, target=104
    valid_target_first_subs = [
        {
            "symbol": "NVDA",
            "source_id": "polygon",
            "adjustment": "split_adjusted",
            "bar_start_utc": "2026-10-06T13:30:00Z",
            "bar_end_utc": "2026-10-06T13:31:00Z",
            "open": 100.0,
            "high": 105.0,
            "low": 99.5,
            "close": 104.5,
            "closed": True,
        },
        {
            "symbol": "NVDA",
            "source_id": "polygon",
            "adjustment": "split_adjusted",
            "bar_start_utc": "2026-10-06T13:31:00Z",
            "bar_end_utc": "2026-10-06T13:32:00Z",
            "open": 104.5,
            "high": 104.5,
            "low": 97.0,
            "close": 98.5,
            "closed": True,
        },
        {
            "symbol": "NVDA",
            "source_id": "polygon",
            "adjustment": "split_adjusted",
            "bar_start_utc": "2026-10-06T13:32:00Z",
            "bar_end_utc": "2026-10-06T13:33:00Z",
            "open": 98.5,
            "high": 102.0,
            "low": 98.5,
            "close": 101.0,
            "closed": True,
        },
        {
            "symbol": "NVDA",
            "source_id": "polygon",
            "adjustment": "split_adjusted",
            "bar_start_utc": "2026-10-06T13:33:00Z",
            "bar_end_utc": "2026-10-06T13:34:00Z",
            "open": 101.0,
            "high": 103.5,
            "low": 100.5,
            "close": 103.0,
            "closed": True,
        },
    ]

    common_parent_kwargs = dict(
        open_price=100.0,
        high_price=105.0,
        low_price=97.0,
        close_price=103.0,
        stop_price=98.0,
        target_price=104.0,
        side="LONG",
        parent_symbol="NVDA",
        parent_source_id="polygon",
        parent_adjustment="split_adjusted",
        expected_sub_bar_count=4,
        parent_start_utc="2026-10-06T13:30:00Z",
        parent_end_utc="2026-10-06T13:34:00Z",
    )

    # 1. Valid complete matching lower-TF hitting 104 before 98 -> TARGET_FIRST
    ok_res = resolve_intrabar_stop_and_target(
        **common_parent_kwargs,
        lower_tf_bars=valid_target_first_subs,
    )
    assert ok_res["outcome"] == "TARGET_FIRST"
    assert ok_res["factual_order"] == "TARGET_FIRST"
    assert ok_res["resolution_rule"] == "DISAMBIGUATED_BY_LOWER_TF"
    assert ok_res["ambiguous_bar"] is False
    assert ok_res["lower_tf_evidence_valid"] is True
    assert ok_res["disambiguated_by_lower_tf"] is True
    assert ok_res["raw_fill_price"] == pytest.approx(104.0)

    tracker = ExecutionDiagnosticsTracker()
    tracker.record_intrabar_resolution(ok_res)
    diag = tracker.to_dict()
    assert diag["disambiguated_bars_count"] == 1
    assert diag["lower_tf_evidence_used"] is True
    assert diag["ambiguous_bars_count"] == 0

    # 2. Valid lower-TF hitting 98 before 104 -> STOP_FIRST (disambiguated, NOT ambiguous)
    valid_stop_first_subs = [
        {**valid_target_first_subs[0], "open": 100.0, "high": 100.5, "low": 97.0, "close": 97.5},
        {**valid_target_first_subs[1], "open": 97.5, "high": 105.0, "low": 97.5, "close": 104.5},
        {**valid_target_first_subs[2], "open": 104.5, "high": 104.5, "low": 100.5, "close": 101.0},
        {**valid_target_first_subs[3], "open": 101.0, "high": 103.5, "low": 100.5, "close": 103.0},
    ]
    sf_res = resolve_intrabar_stop_and_target(
        **common_parent_kwargs,
        lower_tf_bars=valid_stop_first_subs,
    )
    assert sf_res["outcome"] == "STOP_FIRST"
    assert sf_res["factual_order"] == "STOP_FIRST"
    assert sf_res["resolution_rule"] == "DISAMBIGUATED_BY_LOWER_TF"
    assert sf_res["ambiguous_bar"] is False
    assert sf_res["lower_tf_evidence_valid"] is True

    # 3. Mismatched source_id -> REJECTED -> UNKNOWN + conservative STOP_FIRST
    bad_source = [{**b, "source_id": "yahoo"} for b in valid_target_first_subs]
    res_src = resolve_intrabar_stop_and_target(**common_parent_kwargs, lower_tf_bars=bad_source)
    assert res_src["factual_order"] == "UNKNOWN"
    assert res_src["ambiguous_bar"] is True
    assert res_src["outcome"] == "STOP_FIRST"
    assert res_src["resolution_rule"] == "CONSERVATIVE_STOP_FIRST"
    assert res_src["lower_tf_evidence_valid"] is False
    assert res_src["lower_tf_reject_reason"] == "SOURCE_MISMATCH"

    # 4. Duplicate minute timestamp -> REJECTED
    dup_subs = [
        valid_target_first_subs[0],
        {**valid_target_first_subs[1], "bar_start_utc": valid_target_first_subs[0]["bar_start_utc"]},
        valid_target_first_subs[2],
        valid_target_first_subs[3],
    ]
    res_dup = resolve_intrabar_stop_and_target(**common_parent_kwargs, lower_tf_bars=dup_subs)
    assert res_dup["factual_order"] == "UNKNOWN"
    assert res_dup["ambiguous_bar"] is True
    assert res_dup["lower_tf_reject_reason"] == "DUPLICATE_SUB_BAR_TIMESTAMP"

    # 5. Missing final minute -> REJECTED
    missing_final = valid_target_first_subs[:-1]
    res_miss = resolve_intrabar_stop_and_target(**common_parent_kwargs, lower_tf_bars=missing_final)
    assert res_miss["factual_order"] == "UNKNOWN"
    assert res_miss["ambiguous_bar"] is True
    assert res_miss["lower_tf_evidence_valid"] is False

    # 6. Same-minute dual touch -> factual_order UNKNOWN + conservative STOP_FIRST
    same_min_subs = [
        {**valid_target_first_subs[0], "open": 100.0, "high": 105.0, "low": 97.0, "close": 101.0},
        {**valid_target_first_subs[1], "open": 101.0, "high": 102.0, "low": 100.0, "close": 101.5},
        {**valid_target_first_subs[2], "open": 101.5, "high": 102.5, "low": 101.0, "close": 102.0},
        {**valid_target_first_subs[3], "open": 102.0, "high": 103.5, "low": 101.5, "close": 103.0},
    ]
    res_same = resolve_intrabar_stop_and_target(**common_parent_kwargs, lower_tf_bars=same_min_subs)
    assert res_same["factual_order"] == "UNKNOWN"
    assert res_same["ambiguous_bar"] is True
    assert res_same["outcome"] == "STOP_FIRST"
    assert res_same["resolution_rule"] == "CONSERVATIVE_STOP_FIRST"
    assert res_same["lower_tf_reject_reason"] == "SAME_SUB_BAR_DUAL_TOUCH"

    # 7. Scorecard evaluation with valid & invalid lower-TF NEVER mutates frozen judgment fields
    frz = freeze_direction_judgment(
        symbol="NVDA",
        timeframe="1d",
        direction="UP",
        anchor_price=100.0,
        stop_price=98.0,
        target_price=104.0,
        rule_version="chanlun_v5_a04",
        snapshot_sha256="a" * 64,
        published_at_utc="2026-10-05T20:00:00Z",
    )
    jid = frz["judgment_id"]
    parent_bar = {
        "date": "2026-10-06",
        "source_id": "polygon",
        "adjustment": "split_adjusted",
        "expected_sub_bar_count": 4,
        "bar_start_utc": "2026-10-06T13:30:00Z",
        "bar_end_utc": "2026-10-06T13:34:00Z",
        "open": 100.0,
        "high": 105.0,
        "low": 97.0,
        "close": 103.0,
        "volume": 5_000_000.0,
        "closed": True,
    }
    ev_valid = evaluate_direction_scorecard(
        judgment_id=jid,
        bars_override=[parent_bar],
        lower_tf_bars_by_bar={"2026-10-06": valid_target_first_subs},
    )
    assert ev_valid["items"][0]["plan_outcome"]["factual_order"] == "TARGET_FIRST"
    assert ev_valid["items"][0]["plan_outcome"]["resolution_rule"] == "DISAMBIGUATED_BY_LOWER_TF"

    # Re-evaluate while PENDING with bad evidence -> reverts to UNKNOWN, frozen fields completely untouched
    ev_bad = evaluate_direction_scorecard(
        judgment_id=jid,
        bars_override=[parent_bar],
        lower_tf_bars_by_bar={"2026-10-06": bad_source},
    )
    assert ev_bad["items"][0]["plan_outcome"]["factual_order"] == "UNKNOWN"
    fetched = get_direction_judgment(jid)
    assert fetched["anchor_price"] == pytest.approx(100.0)
    assert fetched["stop_price"] == pytest.approx(98.0)
    assert fetched["target_price"] == pytest.approx(104.0)
    assert fetched["direction"] == "UP"
    assert fetched["rule_version"] == "chanlun_v5_a04"
    assert fetched["snapshot_sha256"] == "a" * 64
    assert fetched["published_at_utc"] == "2026-10-05T20:00:00Z"


# ===========================================================================
# A05: Gap-open fill at open (NOT stop) + Unfilled pending plan zero fake PnL
# ===========================================================================
def test_a05_gap_open_fills_and_unfilled_pending_plan_zero_fake_pnl(isolated_stage5_db: TestClient):
    """Manual §11.2 A05: LONG stop=98, gap_ohlc=[95,97,93,96] -> raw fill=95 (NOT 98); unfilled plan -> 0 fake PnL."""
    # 1. LONG gap-down past stop: [95, 97, 93, 96] -> fill at 95, NOT 98
    gap_dn = resolve_intrabar_stop_and_target(
        open_price=95.0,
        high_price=97.0,
        low_price=93.0,
        close_price=96.0,
        stop_price=98.0,
        target_price=104.0,
        side="LONG",
    )
    assert gap_dn["outcome"] == "STOP_FIRST"
    assert gap_dn["factual_order"] == "STOP_FIRST"
    assert gap_dn["gap_fill"] is True
    assert gap_dn["ambiguous_bar"] is False
    assert gap_dn["resolution_rule"] == "GAP_THROUGH_STOP"
    assert gap_dn["raw_fill_price"] == pytest.approx(95.0)

    # 2. LONG gap-up past target even when bar later drops below stop -> TARGET_FIRST at open!
    gap_up_then_drop = resolve_intrabar_stop_and_target(
        open_price=106.0,
        high_price=108.0,
        low_price=95.0,
        close_price=97.0,
        stop_price=98.0,
        target_price=104.0,
        side="LONG",
    )
    assert gap_up_then_drop["outcome"] == "TARGET_FIRST"
    assert gap_up_then_drop["factual_order"] == "TARGET_FIRST"
    assert gap_up_then_drop["gap_fill"] is True
    assert gap_up_then_drop["ambiguous_bar"] is False
    assert gap_up_then_drop["resolution_rule"] == "GAP_THROUGH_TARGET"
    assert gap_up_then_drop["raw_fill_price"] == pytest.approx(106.0)

    # 3. Symmetric SHORT gap-open checks
    short_gap_stop = resolve_intrabar_stop_and_target(
        open_price=105.0,
        high_price=107.0,
        low_price=94.0,
        close_price=95.0,
        stop_price=102.0,
        target_price=96.0,
        side="SHORT",
    )
    assert short_gap_stop["outcome"] == "STOP_FIRST"
    assert short_gap_stop["raw_fill_price"] == pytest.approx(105.0)
    assert short_gap_stop["gap_fill"] is True
    assert short_gap_stop["ambiguous_bar"] is False

    short_gap_tgt = resolve_intrabar_stop_and_target(
        open_price=94.0,
        high_price=106.0,
        low_price=93.0,
        close_price=104.0,
        stop_price=102.0,
        target_price=96.0,
        side="SHORT",
    )
    assert short_gap_tgt["outcome"] == "TARGET_FIRST"
    assert short_gap_tgt["raw_fill_price"] == pytest.approx(94.0)
    assert short_gap_tgt["gap_fill"] is True
    assert short_gap_tgt["ambiguous_bar"] is False

    # 4. Pending unfilled plan when price rises away from entry_zone -> direction recorded, ZERO fake fill/PnL
    frz_unfilled = freeze_direction_judgment(
        symbol="AAPL",
        timeframe="1d",
        direction="UP",
        anchor_price=100.0,
        entry_zone_low=96.0,
        entry_zone_high=97.0,
        stop_price=94.0,
        target_price=108.0,
        published_at_utc="2026-10-05T20:00:00Z",
        source_kind="FORWARD_PAPER",
    )
    td_dates = _trading_dates_us(date(2026, 10, 5), 12)
    rally_bars = [
        {
            "date": d_str,
            "open": 101.0 + i * 0.8,
            "high": 102.5 + i * 0.8,
            "low": 100.5 + i * 0.8,  # Always > 97.0, NEVER touches entry_zone [96, 97]!
            "close": 102.0 + i * 0.8,
            "volume": 3_000_000.0,
            "closed": True,
        }
        for i, d_str in enumerate(td_dates)
    ]
    ev = evaluate_direction_scorecard(judgment_id=frz_unfilled["judgment_id"], bars_override=rally_bars)
    item = ev["items"][0]
    assert item["horizon_outcomes"]["1"]["hit"] is True
    assert item["horizon_outcomes"]["12"]["hit"] is True
    po = item["plan_outcome"]
    assert po["status"] == "EXPIRED_UNFILLED"
    assert po["filled"] is False
    assert po["entry_fill_price"] is None
    assert po["raw_exit_price"] is None
    assert po["gross_return_pct"] is None
    assert po["net_return_pct"] is None

    sc = get_direction_scorecard(symbol="AAPL", timeframe="1d")
    pe = sc["summary"]["plan_execution_stats"]
    assert pe["plans_total"] == 1
    assert pe["triggered_count"] == 0
    assert pe["expired_unfilled_count"] == 1
    assert pe["trigger_rate"] == pytest.approx(0.0)
    assert pe["post_trigger_net_expectancy_pct"] is None

    # 5. Replay planner also gives ZERO fake fill/PnL when unfilled OR invalidated before entry
    replay_unfilled = evaluate_replay_outcome(
        {
            "symbol": "AAPL",
            "direction": "LONG",
            "entry_zone": [96.0, 97.0],
            "stop_loss": 94.0,
            "target_1": 108.0,
        },
        {"close": 100.0},
        rally_bars,
    )
    assert replay_unfilled["status"] == "ENTRY_NOT_TRIGGERED"
    assert replay_unfilled["entry_triggered"] is False
    assert replay_unfilled["entry_fill_price"] is None
    assert replay_unfilled["gross_return_pct"] is None
    assert replay_unfilled["net_return_pct"] is None

    replay_inv = evaluate_replay_outcome(
        {
            "symbol": "AAPL",
            "direction": "LONG",
            "entry_zone": [96.0, 97.0],
            "stop_loss": 94.0,
            "target_1": 108.0,
        },
        {"close": 100.0},
        [{"date": "2026-10-06", "open": 92.0, "high": 93.0, "low": 91.0, "close": 92.5, "volume": 1_000_000.0}],
    )
    assert replay_inv["status"] == "INVALIDATED_BEFORE_ENTRY"
    assert replay_inv["entry_triggered"] is False
    assert replay_inv["net_return_pct"] is None


# ===========================================================================
# A09: Read-side alert isolation, closed-bar guard, dedupe, terminal invalidation
# ===========================================================================
def test_a09_read_isolation_closed_bars_dedupe_invalidation_and_retrigger(
    isolated_stage5_db: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Manual §7.1 & §11.2 A09: GET summary read-only; dedupe across restart/replay; terminal invalidation."""
    client = isolated_stage5_db
    monkeypatch.setattr(
        "security.url_guard._resolve_host_ips",
        lambda host, port: iter(["1.1.1.1"]),
    )
    replace_watchlist(["NVDA"])

    secret_hook = "https://open.feishu.cn/open-apis/bot/v2/hook/a09-stage5-token"
    assert (
        client.post(
            "/api/settings/webhook",
            json={"provider": "feishu", "url": secret_hook, "enabled": True},
        ).status_code
        == 200
    )

    webhook_calls: List[Dict[str, Any]] = []

    class _OkResp:
        status_code = 200

    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, json=None, timeout=8.0, **kw: (webhook_calls.append({"url": url, "json": json}) or _OkResp()),
    )

    range_bars = _make_wave_bars(
        [(0, 82.0), (10, 110.0), (20, 98.0), (30, 109.0), (40, 99.0), (50, 104.0)]
    )
    breakout_bars = _make_wave_bars(
        [(0, 82.0), (10, 110.0), (20, 98.0), (30, 109.0), (40, 99.0), (52, 124.0)]
    )
    current_bars = {"NVDA": list(breakout_bars)}

    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": "NVIDIA",
            "price": current_bars["NVDA"][-1]["close"],
            "currency": "USD",
            "quality_status": QualityStatus.DELAYED,
        },
    )
    monkeypatch.setattr(
        gateway,
        "get_trend_bars",
        lambda sym, interval="1d", period=None, force_refresh=False: (
            list(current_bars["NVDA"]),
            {"source": "mock", "quality_status": QualityStatus.DELAYED, "interval": interval},
        ),
    )

    # 1. GET /api/trend/watchlist/summary MUST be strictly read-only (0 alerts, 0 DB mutations, 0 webhooks!)
    for _ in range(3):
        r_sum = client.get("/api/trend/watchlist/summary")
        assert r_sum.status_code == 200, r_sum.text
        body_sum = r_sum.json()
        assert body_sum["new_alerts_count"] == 0
        assert body_sum["new_alerts"] == []

    db = database.SessionLocal()
    try:
        assert db.query(TrendAlertEvent).count() == 0
        assert db.query(TrendMonitorState).count() == 0
    finally:
        db.close()
    assert len(webhook_calls) == 0

    # 2. Unclosed intraday bar appended to range_bars MUST NOT flip fingerprint or trigger breakout alert
    current_bars["NVDA"] = list(range_bars)
    s_base = client.post("/api/trend/watchlist/scan", json={"refresh": False}).json()
    assert s_base["new_alerts_count"] == 0

    unclosed_spike = {
        **breakout_bars[-1],
        "date": "2025-03-19",
        "label": "2025-03-19",
        "time": "2025-03-19",
        "open": 105.0,
        "high": 130.0,
        "low": 104.0,
        "close": 128.0,
        "closed": False,
        "is_closed": False,
    }
    current_bars["NVDA"] = [*range_bars, unclosed_spike]
    s_unclosed = client.post("/api/trend/watchlist/scan", json={"refresh": False}).json()
    assert s_unclosed["new_alerts_count"] == 0
    assert len(webhook_calls) == 0

    # 3. Deterministic A09 lifecycle via process_opportunity_alert_event:
    #    - Unclosed bar ignored
    res_uncl = trend_monitor.process_opportunity_alert_event(
        symbol="NVDA",
        strategy_version="chanlun_v5",
        direction="LONG",
        timeframe="1d",
        session="US",
        trigger_bar="2026-10-06",
        rule_event_id="3B_BREAKOUT",
        active=True,
        bar_closed=False,
        dispatch_webhook=True,
    )
    assert res_uncl["emitted"] is False
    assert res_uncl["reason"] == "UNCLOSED_BAR_IGNORED"
    assert len(webhook_calls) == 0

    #    - First valid closed trigger emits ONCE and fires webhook ONCE
    res_t1 = trend_monitor.process_opportunity_alert_event(
        symbol="NVDA",
        strategy_version="chanlun_v5",
        direction="LONG",
        timeframe="1d",
        session="US",
        trigger_bar="2026-10-06",
        rule_event_id="3B_BREAKOUT",
        active=True,
        bar_closed=True,
        dispatch_webhook=True,
    )
    assert res_t1["emitted"] is True
    assert res_t1["state"] == "ACTIVE"
    assert res_t1["webhook_dispatched"] is True
    first_dkey = res_t1["dedupe_key"]
    assert first_dkey is not None
    assert len(webhook_calls) == 1

    #    - Repeated refresh / duplicate delivery -> 0 new alerts, 0 duplicate webhooks
    res_dup = trend_monitor.process_opportunity_alert_event(
        symbol="NVDA",
        strategy_version="chanlun_v5",
        direction="LONG",
        timeframe="1d",
        session="US",
        trigger_bar="2026-10-06",
        rule_event_id="3B_BREAKOUT",
        active=True,
        bar_closed=True,
        dispatch_webhook=True,
    )
    assert res_dup["emitted"] is False
    assert res_dup["reason"] == "DUPLICATE_DEDUPE_KEY"
    assert res_dup["webhook_dispatched"] is False
    assert len(webhook_calls) == 1

    #    - Simulated restart (wiping monitor state row while alert ledger survives) -> STILL 0 duplicates!
    db = database.SessionLocal()
    try:
        db.query(TrendMonitorState).filter_by(symbol="NVDA").delete()
        db.commit()
    finally:
        db.close()

    res_after_restart = trend_monitor.process_opportunity_alert_event(
        symbol="NVDA",
        strategy_version="chanlun_v5",
        direction="LONG",
        timeframe="1d",
        session="US",
        trigger_bar="2026-10-06",
        rule_event_id="3B_BREAKOUT",
        active=True,
        bar_closed=True,
        dispatch_webhook=True,
    )
    assert res_after_restart["emitted"] is False
    assert res_after_restart["reason"] == "DUPLICATE_DEDUPE_KEY"
    assert len(webhook_calls) == 1

    #    - Explicit invalidation emits independent OPPORTUNITY_INVALIDATED terminal event
    res_inv = trend_monitor.process_opportunity_alert_event(
        symbol="NVDA",
        strategy_version="chanlun_v5",
        direction="LONG",
        timeframe="1d",
        session="US",
        trigger_bar="2026-10-07",
        rule_event_id="3B_BREAKOUT",
        active=False,
        bar_closed=True,
        dispatch_webhook=True,
    )
    assert res_inv["emitted"] is True
    assert res_inv["state"] == "INVALIDATED"
    assert res_inv["alert"]["change_type"] == "OPPORTUNITY_INVALIDATED"
    assert res_inv["dedupe_key"] != first_dkey
    assert len(webhook_calls) == 2

    #    - Late / stale payload (older trigger_bar 2026-10-06 or same bar 2026-10-07) NEVER reverts terminal state
    res_stale = trend_monitor.process_opportunity_alert_event(
        symbol="NVDA",
        strategy_version="chanlun_v5",
        direction="LONG",
        timeframe="1d",
        session="US",
        trigger_bar="2026-10-07",
        rule_event_id="LATE_REPLAY_EVENT",
        active=True,
        bar_closed=True,
        dispatch_webhook=True,
    )
    assert res_stale["emitted"] is False
    assert res_stale["state"] == "INVALIDATED"
    assert res_stale["reason"] == "STALE_PAYLOAD_REJECTED"
    assert len(webhook_calls) == 2

    #    - Genuine second independent trigger after deactivation (new trigger_bar 2026-10-09 & new rule_event_id)
    res_t2 = trend_monitor.process_opportunity_alert_event(
        symbol="NVDA",
        strategy_version="chanlun_v5",
        direction="LONG",
        timeframe="1d",
        session="US",
        trigger_bar="2026-10-09",
        rule_event_id="3B_SECOND_WAVE",
        active=True,
        bar_closed=True,
        dispatch_webhook=True,
    )
    assert res_t2["emitted"] is True
    assert res_t2["state"] == "ACTIVE"
    assert res_t2["dedupe_key"] not in (first_dkey, res_inv["dedupe_key"])
    assert len(webhook_calls) == 3

    #    - Direct idempotent webhook guard on already-sent dedupe_key skips re-firing HTTP post
    wh_skip = trend_monitor.dispatch_webhook_message(
        title="dup",
        summary="dup",
        symbol="NVDA",
        change_type="NEW_BUY_POINT",
        dedupe_key=first_dkey,
    )
    assert wh_skip["ok"] is True
    assert wh_skip.get("deduped") is True
    assert len(webhook_calls) == 3


def test_a09_sqlite_additive_migration_for_missing_dedupe_key_column(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Older SQLite DBs lacking `trend_alert_events.dedupe_key` migrate cleanly without data loss."""
    old_url = str(database.engine.url)
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)
    legacy_db = tmp_path / "legacy_trend.sqlite3"
    try:
        database.rebind_database_engine(f"sqlite:///{legacy_db.as_posix()}")
        with database.engine.begin() as conn:
            conn.execute(
                sa_text(
                    """
                    CREATE TABLE trend_alert_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        symbol VARCHAR(32) NOT NULL,
                        change_type VARCHAR(48) NOT NULL,
                        severity VARCHAR(16) NOT NULL,
                        title VARCHAR(256) NOT NULL,
                        summary TEXT NOT NULL,
                        prev_state_label VARCHAR(128),
                        new_state_label VARCHAR(128) NOT NULL,
                        fingerprint VARCHAR(64) NOT NULL,
                        is_read BOOLEAN NOT NULL DEFAULT 0,
                        webhook_sent BOOLEAN NOT NULL DEFAULT 0,
                        created_at DATETIME NOT NULL
                    )
                    """
                )
            )
        trend_monitor._trend_alert_schema_ready_engine_id = None
        trend_monitor._ensure_trend_alert_schema()
        cols = {c["name"] for c in sa_inspect(database.engine).get_columns("trend_alert_events")}
        assert "dedupe_key" in cols
    finally:
        database.rebind_database_engine(old_url)


# ===========================================================================
# A10: Extended Direction Scorecard (1/3/5/12 bars, gaps, ties, neutrals, 1-5 TDs, idempotency)
# ===========================================================================
def test_a10_extended_scorecard_horizons_gaps_ties_neutral_trading_days_and_idempotency(
    isolated_stage5_db: TestClient,
):
    """Manual §7.2 & §11.2 A10: 1/3/5/12-bar pure direction, gap non-shifting, ties, neutral exclusion, 1-5 TDs, idempotency."""
    pub_date = date(2026, 10, 5)  # Monday (US trading day)
    pub_iso = "2026-10-05T20:00:00Z"

    # Freeze UP, DOWN, NEUTRAL on Monday + 1 UP on Saturday (non-trading day -> day 1 = Monday 2026-10-05!)
    j_up = freeze_direction_judgment(
        symbol="MSFT",
        timeframe="1d",
        direction="UP",
        anchor_price=100.0,
        published_at_utc=pub_iso,
        source_kind="FORWARD_PAPER",
    )
    j_dn = freeze_direction_judgment(
        symbol="MSFT",
        timeframe="1d",
        direction="DOWN",
        anchor_price=100.0,
        published_at_utc=pub_iso,
        source_kind="BACKTEST",
    )
    j_neu = freeze_direction_judgment(
        symbol="MSFT",
        timeframe="1d",
        direction="NEUTRAL",
        anchor_price=100.0,
        published_at_utc=pub_iso,
        source_kind="HISTORICAL_BACKFILL",
    )
    j_wknd = freeze_direction_judgment(
        symbol="MSFT",
        timeframe="1d",
        direction="UP",
        anchor_price=99.0,
        published_at_utc="2026-10-03T15:00:00Z",  # Saturday!
        source_kind="MANUAL_ACTUAL",
    )

    # 13 trading days starting strictly after Monday 2026-10-05 (skips Sat/Sun automatically!)
    td_days = _trading_dates_us(pub_date, 13)
    # Include Monday 2026-10-05 bar for the Saturday-published judgment + weekend dummy bar (must be skipped!)
    bar_mon = {
        "date": "2026-10-05",
        "open": 99.0,
        "high": 100.5,
        "low": 98.5,
        "close": 100.0,
        "volume": 2_000_000.0,
        "closed": True,
    }
    bar_weekend_noise = {
        "date": "2026-10-10",  # Saturday -> MUST be ignored!
        "open": 105.0,
        "high": 106.0,
        "low": 104.0,
        "close": 105.5,
        "volume": 1_000_000.0,
        "closed": True,
    }

    # Stage A: Only 3 post-Monday trading bars available (slot #1 is exact TIE = 100.0; slot #3 = 104.0)
    stage_a_bars = [
        bar_mon,
        {"date": td_days[0], "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 2_000_000.0, "closed": True},  # Slot 1: EXACT TIE!
        {"date": td_days[1], "open": 100.0, "high": 102.5, "low": 99.5, "close": 102.0, "volume": 2_000_000.0, "closed": True},  # Slot 2
        {"date": td_days[2], "open": 102.0, "high": 104.5, "low": 101.5, "close": 104.0, "volume": 2_000_000.0, "closed": True},  # Slot 3
    ]
    evaluate_direction_scorecard(symbol="MSFT", timeframe="1d", bars_override=stage_a_bars)
    sc_a = get_direction_scorecard(symbol="MSFT", timeframe="1d")
    by_id_a = {it["judgment_id"]: it for it in sc_a["items"]}

    # Pre-12-bar legacy status stays PENDING
    assert by_id_a[j_up["judgment_id"]]["eval_status"] == "PENDING"
    assert by_id_a[j_up["judgment_id"]]["completed_bars_count"] == 3

    # Exact tie on bar #1 -> outcome=="TIE", is_tie=True, hit=False (NOT counted as hit!)
    assert by_id_a[j_up["judgment_id"]]["horizon_outcomes"]["1"]["outcome"] == "TIE"
    assert by_id_a[j_up["judgment_id"]]["horizon_outcomes"]["1"]["is_tie"] is True
    assert by_id_a[j_up["judgment_id"]]["horizon_outcomes"]["1"]["hit"] is False
    assert by_id_a[j_dn["judgment_id"]]["horizon_outcomes"]["1"]["outcome"] == "TIE"
    assert by_id_a[j_neu["judgment_id"]]["horizon_outcomes"]["1"]["outcome"] == "NEUTRAL"
    assert by_id_a[j_neu["judgment_id"]]["horizon_outcomes"]["1"]["hit"] is None

    # Bar #3 matured (104 > 100 -> UP=HIT, DOWN=MISS, NEUTRAL=NEUTRAL)
    assert by_id_a[j_up["judgment_id"]]["horizon_outcomes"]["3"]["hit"] is True
    assert by_id_a[j_dn["judgment_id"]]["horizon_outcomes"]["3"]["hit"] is False
    # Bar #5 & #12 still PENDING (market hasn't reached them yet!)
    assert by_id_a[j_up["judgment_id"]]["horizon_outcomes"]["5"]["status"] == "PENDING"
    assert by_id_a[j_up["judgment_id"]]["horizon_outcomes"]["12"]["status"] == "PENDING"

    # Weekend-published judgment: trading day 1 MUST be Monday 2026-10-05 (next regular trading day!)
    assert by_id_a[j_wknd["judgment_id"]]["trading_day_horizons"]["1"]["target_trading_date"] == "2026-10-05"
    assert by_id_a[j_wknd["judgment_id"]]["trading_day_horizons"]["1"]["status"] == "MATURED"
    assert by_id_a[j_wknd["judgment_id"]]["trading_day_horizons"]["1"]["hit"] is True

    # Stage B: Advance through 13 trading days, DROPPING slot #5 (td_days[4]) to test missing-bar gap!
    stage_b_bars: List[Dict[str, Any]] = [bar_mon, bar_weekend_noise]
    for idx_d, d_str in enumerate(td_days):
        if idx_d == 4:
            # Intentionally omit slot #5! Bar #6 (td_days[5]) MUST NEVER shift into slot #5!
            continue
        c_px = 100.0 if idx_d == 0 else (101.0 + idx_d)
        stage_b_bars.append(
            {
                "date": d_str,
                "open": c_px - 0.5,
                "high": c_px + 1.0,
                "low": c_px - 1.0,
                "close": c_px,
                "volume": 2_500_000.0,
                "closed": True,
            }
        )

    ev_b1 = evaluate_direction_scorecard(symbol="MSFT", timeframe="1d", bars_override=stage_b_bars)
    assert ev_b1["matured_count"] == 4

    sc_b1 = get_direction_scorecard(symbol="MSFT", timeframe="1d")
    by_id_b1 = {it["judgment_id"]: it for it in sc_b1["items"]}

    # Slot #5 MUST be MISSING_DATA (NOT shifted from bar #6 td_days[5]!)
    h5_up = by_id_b1[j_up["judgment_id"]]["horizon_outcomes"]["5"]
    assert h5_up["status"] == "MISSING_DATA"
    assert h5_up["excluded_missing"] is True
    assert h5_up["expected_slot_date"] == td_days[4]
    assert h5_up["bar_date"] is None

    # Trading day #5 for Monday-published UP is ALSO td_days[4] -> MISSING_DATA (never shifted!)
    td5_up = by_id_b1[j_up["judgment_id"]]["trading_day_horizons"]["5"]
    assert td5_up["status"] == "MISSING_DATA"
    assert td5_up["target_trading_date"] == td_days[4]

    # Verify summary stats: neutral separated, ties counted separately, missing excluded
    s1 = sc_b1["summary"]
    assert s1["neutral_count"] == 1
    assert s1["directional_matured_count"] == 3  # j_up, j_dn, j_wknd (j_neu excluded!)
    assert s1["horizon_direction_stats"]["1"]["tie_count"] == 2
    assert s1["horizon_direction_stats"]["1"]["neutral_count"] == 1
    assert s1["horizon_direction_stats"]["5"]["excluded_missing_count"] >= 2
    assert s1["benchmarks"]["always_bullish"]["hit_rate"] is not None
    assert s1["benchmarks"]["buy_and_hold"]["mean_return_pct"] is not None
    assert s1["source_kind_breakdown"] == {
        "FORWARD_PAPER": 1,
        "BACKTEST": 1,
        "HISTORICAL_BACKFILL": 1,
        "MANUAL_ACTUAL": 1,
    }

    # Stage C: Strict idempotency — re-evaluating 3 times on same dataset NEVER changes counts or matures again
    for _ in range(3):
        ev_rep = evaluate_direction_scorecard(symbol="MSFT", timeframe="1d", bars_override=stage_b_bars)
        assert ev_rep["evaluated_count"] == 0
        assert ev_rep["matured_count"] == 0

    sc_b2 = get_direction_scorecard(symbol="MSFT", timeframe="1d")
    assert sc_b2["summary"] == sc_b1["summary"]

    # Stage D: Multi-timeframe comparison + intraday 1h uses real trading-day close (NOT fixed bar count)
    j_1h = freeze_direction_judgment(
        symbol="MSFT",
        timeframe="1h",
        direction="UP",
        anchor_price=100.0,
        published_at_utc="2026-10-05T14:30:00Z",  # 10:30 ET Monday
        source_kind="FORWARD_PAPER",
    )
    # Only 2 afternoon bars on Monday (still same day) + 2 midday bars on Tuesday (NOT yet market close!)
    intraday_bars = [
        {
            "bar_start_utc": "2026-10-05T14:00:00Z",  # Starts BEFORE freeze -> MUST be excluded!
            "bar_end_utc": "2026-10-05T15:00:00Z",
            "date": "2026-10-05T14:00:00Z",
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 500_000.0,
            "closed": True,
        },
        {
            "bar_start_utc": "2026-10-05T15:30:00Z",  # Post-freeze bar #1 (Monday 11:30 ET)
            "bar_end_utc": "2026-10-05T16:30:00Z",
            "date": "2026-10-05T15:30:00Z",
            "open": 100.5,
            "high": 102.0,
            "low": 100.0,
            "close": 101.5,
            "volume": 500_000.0,
            "closed": True,
        },
        {
            "bar_start_utc": "2026-10-06T13:30:00Z",  # Tuesday 09:30 ET (NOT market close!)
            "bar_end_utc": "2026-10-06T14:30:00Z",
            "date": "2026-10-06T13:30:00Z",
            "open": 101.5,
            "high": 103.0,
            "low": 101.0,
            "close": 102.5,
            "volume": 500_000.0,
            "closed": True,
        },
    ]
    ev_1h = evaluate_direction_scorecard(judgment_id=j_1h["judgment_id"], bars_override=intraday_bars)
    it_1h = ev_1h["items"][0]
    # Pre-freeze bar starting 14:00Z excluded -> only 2 post-freeze bars counted!
    assert it_1h["completed_bars_count"] == 2
    assert it_1h["horizon_outcomes"]["1"]["hit"] is True
    # Trading day 1 (Tuesday 2026-10-06) has NOT reached 16:00 ET close yet -> MUST remain PENDING!
    assert it_1h["trading_day_horizons"]["1"]["target_trading_date"] == "2026-10-06"
    assert it_1h["trading_day_horizons"]["1"]["status"] == "PENDING"

    sc_all = get_direction_scorecard(symbol="MSFT")
    assert set(sc_all["summary"]["by_timeframe"].keys()) == {"1d", "1h"}
