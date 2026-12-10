"""Comprehensive offline unit & adversarial tests for QuantPilot-AI v3.3 Radar Risk Suite.

Covers Packages A + B + C with zero external network calls:
- VIX term-structure state machine (backwardation brake, washout window, anti-rebound lock, causal ffill)
- Cross-market liquidity 3-factor monitor & defensive-flight divergence (spot vs overnight futures proxy)
- Single-stock ATR crash halt, intraday guillotine flush, 3-day anti-knife cooldown, inverse ETF exemption
- LLM hard risk lock & post-generation regex safety net
- Mirror/leveraged ETF mutual-exclusion in RiskGuard
- Tiered Veto enforcement (VETO_BLOCK vs REDUCE_HALF + force_human_confirm)
- Zero-lookahead Signal Ledger (idempotency, EOD/T+3/T+5/MAE/MFE backfill, LONG vs BEAR_DEFENSE split)
- Stock split self-healing & unhealed split false stop-loss alert suppression
- US options anomaly wall, directional dollar PCR, ATM straddle expected move & non-US graceful skip
- US Tier-1 macro calendar parsing & [-5m, +15m] blackout boundaries
- FastAPI route integration tests
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_gateway.split_guard import detect_and_heal_bars, match_standard_split_factor, set_split_lookup_fn
from database import SessionLocal
from main import app
from models.alerts import PriceAlert
from models.signal_ledger import SignalLedgerEntry
from services.macro_calendar import (
    clear_macro_calendar_cache,
    evaluate_macro_blackout,
    parse_forexfactory_events,
    set_macro_calendar_fetcher,
)
from services.market_regime import (
    RISK_OVERRIDE_BANNER,
    apply_post_risk_safety_net,
    clear_regime_cache,
    compute_cross_market_liquidity_from_series,
    compute_defensive_flight_from_changes,
    compute_vix_regime_from_series,
    evaluate_crash_halt,
    evaluate_llm_risk_lock,
    set_quote_change_fetcher,
    set_series_fetcher,
)
from services.options_wall import (
    analyze_options_chain,
    clear_options_cache,
    get_options_wall,
    select_main_expiration,
    set_options_chain_fetcher,
)
from services.price_alerts import check_all_price_alerts, create_price_alert, ensure_alert_tables
from services.signal_ledger import (
    backfill_open_signals,
    ensure_signal_ledger_tables,
    evaluate_signal_hit,
    get_signal_ledger_summary,
    record_signal_event,
)
from trading.ai_veto import evaluate_trade_veto
from trading.brokers.base import OrderRequest
from trading.risk_guard import RiskGuard, find_mirror_conflicts


@pytest.fixture(autouse=True)
def _clean_seams_and_tables():
    clear_regime_cache()
    clear_macro_calendar_cache()
    clear_options_cache()
    set_series_fetcher(None)
    set_quote_change_fetcher(None)
    set_macro_calendar_fetcher(None)
    set_options_chain_fetcher(None)
    set_split_lookup_fn(None)

    ensure_signal_ledger_tables()
    ensure_alert_tables()
    db = SessionLocal()
    try:
        db.query(SignalLedgerEntry).delete()
        db.query(PriceAlert).delete()
        db.commit()
    finally:
        db.close()

    yield

    set_series_fetcher(None)
    set_quote_change_fetcher(None)
    set_macro_calendar_fetcher(None)
    set_options_chain_fetcher(None)
    set_split_lookup_fn(None)
    clear_regime_cache()
    clear_macro_calendar_cache()
    clear_options_cache()


def _seq_dates(n: int, start: date = date(2026, 10, 1)) -> List[str]:
    out: List[str] = []
    cur = start
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# 1. VIX Term Structure State Machine
# ---------------------------------------------------------------------------


def test_vix_regime_backwardation_hard_brake_and_tech_deleverage():
    ds = _seq_dates(12)
    vix = list(zip(ds, [16, 17, 18, 20, 22, 24, 26, 27, 28, 29, 31.5, 32.0]))
    vix3m = list(zip(ds, [19, 19.5, 20, 21, 22, 23, 25, 26, 27, 28, 29.5, 30.0]))
    vxn = list(zip(ds, [20, 21, 22, 24, 26, 28, 30, 32, 34, 35, 37.5, 38.5]))

    snap = compute_vix_regime_from_series(vix, vix3m, vxn, session_code="REGULAR")
    assert snap["available"] is True
    assert snap["state"] == "BACKWARDATION_BRAKE"
    assert snap["hard_brake"] is True
    assert snap["vix_term_ratio"] == round(32.0 / 30.0, 3)
    assert snap["term_structure_state"] == "BACKWARDATION"
    assert snap["tech_deleverage"] is True
    assert snap["vxn_vix_spread"] == 6.5


def test_vix_regime_washout_window_session_lock_and_anti_rebound_guard():
    ds = _seq_dates(10)
    # Peaked at VIX 29.0 (ratio 1.04), cooled to 22.0 (ratio 0.916, -24% dd, down today)
    vix = list(zip(ds, [18, 21, 25, 29.0, 27.5, 26.0, 25.0, 24.0, 23.0, 22.0]))
    vix3m = list(zip(ds, [20, 22, 25, 27.9, 27.0, 26.5, 25.8, 25.0, 24.5, 24.0]))

    reg = compute_vix_regime_from_series(vix, vix3m, session_code="REGULAR")
    assert reg["state"] == "WASHOUT_BOTTOM_WINDOW"
    assert reg["hard_brake"] is False
    assert reg["bottom_window_active"] is True
    assert reg["bottom_premarket_preview"] is False

    # Off-hours: preview only, never activates live green window
    pre = compute_vix_regime_from_series(vix, vix3m, session_code="PRE_MARKET")
    assert pre["bottom_window_active"] is False
    assert pre["bottom_premarket_preview"] is True

    # Anti-rebound spike lock: VIX jumps +5% today (21 -> 22.05) -> blocks washout signal!
    vix_spike = list(zip(ds, [18, 21, 25, 29.0, 27.5, 26.0, 25.0, 23.0, 21.0, 22.05]))
    sp = compute_vix_regime_from_series(vix_spike, vix3m, session_code="REGULAR")
    assert sp["bottom_window_active"] is False
    assert sp["state"] != "WASHOUT_BOTTOM_WINDOW"


def test_vix_regime_causal_ffill_and_honest_degradation():
    # Causal ffill: VIX has today's bar while VIX3M only has yesterday's bar -> uses yesterday's VIX3M, never backfills
    vix = [("2026-10-01", 15.0), ("2026-10-02", 16.0), ("2026-10-05", 18.0)]
    vix3m = [("2026-10-02", 20.0)]  # Missing 2026-10-01 and 2026-10-05
    snap = compute_vix_regime_from_series(vix, vix3m, session_code="REGULAR")
    assert snap["vix_term_ratio"] == round(18.0 / 20.0, 3)

    # Empty data -> honest UNAVAILABLE, never fabricates calm or hard_brake
    empty = compute_vix_regime_from_series([], [])
    assert empty["available"] is False
    assert empty["degraded"] is True
    assert empty["state"] == "UNAVAILABLE"
    assert empty["hard_brake"] is False


# ---------------------------------------------------------------------------
# 2. Cross-Market Liquidity & Defensive Flight
# ---------------------------------------------------------------------------


def test_cross_market_liquidity_levels_and_defensive_flight_modes():
    ds = _seq_dates(8)
    hyg = list(zip(ds, [80, 80, 79.8, 79.5, 79.0, 78.5, 78.0, 77.5]))
    ief = list(zip(ds, [95, 95, 95.1, 95.3, 95.5, 95.8, 96.0, 96.2]))  # HYG/IEF drops > 3%
    dxy = list(zip(ds, [100, 100, 100.2, 100.6, 101.0, 101.4, 101.8, 102.2]))  # +2.2%
    jpy_flat = list(zip(ds, [150, 150, 150, 150, 150, 150, 150, 150]))

    liq2 = compute_cross_market_liquidity_from_series(hyg, ief, dxy, jpy_flat)
    assert liq2["stress_level"] == "danger"
    assert liq2["stress_count"] == 2
    assert liq2["credit_stress"] is True
    assert liq2["dxy_tightening"] is True
    assert liq2["carry_unwind"] is False

    # Single factor -> warn
    dxy_flat = list(zip(ds, [100] * 8))
    liq1 = compute_cross_market_liquidity_from_series(hyg, ief, dxy_flat, jpy_flat)
    assert liq1["stress_level"] == "warn"
    assert liq1["stress_count"] == 1

    # Defensive flight: regular spot vs overnight futures proxy
    df_reg = compute_defensive_flight_from_changes(
        {"TLT": 1.4, "GLD": 1.2, "XLP": 0.9, "XLV": 0.5, "QQQ": -1.6, "SMH": -2.4, "NVDA": -2.0},
        session_code="REGULAR",
    )
    assert df_reg["is_alert"] is True
    assert df_reg["source_mode"] == "spot_basket"
    assert df_reg["flight_score"] == 3.0

    # Overnight missing NQ=F -> degrades cleanly, never uses spot
    df_off_missing = compute_defensive_flight_from_changes({"ZB=F": 1.0, "TLT": 3.0, "QQQ": -4.0}, session_code="OVERNIGHT")
    assert df_off_missing["available"] is False
    assert df_off_missing["is_alert"] is False

    df_off_alert = compute_defensive_flight_from_changes({"NQ=F": -1.8, "ZB=F": 0.9, "GC=F": 1.1}, session_code="OVERNIGHT")
    assert df_off_alert["available"] is True
    assert df_off_alert["is_alert"] is True
    assert df_off_alert["source_mode"] == "futures_proxy"


# ---------------------------------------------------------------------------
# 3. Single-Stock ATR Crash Halt, Guillotine Flush & 3-Day Anti-Knife Cooldown
# ---------------------------------------------------------------------------


def _make_calm_bars(n: int = 18, base: float = 100.0) -> List[Dict]:
    ds = _seq_dates(n)
    return [
        {"date": d, "open": base, "high": base * 1.01, "low": base * 0.99, "close": base, "volume": 1_000_000}
        for d in ds
    ]


def test_crash_halt_atr_guillotine_cooldown_and_inverse_exemption():
    # 1) Base ATR crash (-5.5% drop) -> halt_active
    bars = _make_calm_bars(16, 100.0)
    bars.append({"date": "2026-10-26", "open": 99.0, "high": 99.5, "low": 94.0, "close": 94.5, "volume": 3_000_000})
    res = evaluate_crash_halt("NVDA", bars)
    assert res["halt_active"] is True
    assert res["crash_threshold_pct"] is not None

    # 2) Inverse ETF exemption -> never triggers long crash halt
    inv = evaluate_crash_halt("SQQQ", bars)
    assert inv["exempt_inverse_etf"] is True
    assert inv["halt_active"] is False

    # 3) Intraday guillotine flush (-6.5% from high, -1.5% day) -> halt_active
    bars_g = _make_calm_bars(16, 100.0)
    bars_g.append({"date": "2026-10-26", "open": 102.0, "high": 106.0, "low": 98.0, "close": 98.5, "volume": 2_500_000})
    g = evaluate_crash_halt("AAPL", bars_g)
    assert g["guillotine_flush"] is True
    assert g["halt_active"] is True

    # 4) 3-day anti-knife cooldown: crash bar open=100 close=94 (midpoint=97)
    # Next day weak green bounce open=94.2 close=95.5 (< 97) -> STILL locked in cooldown!
    bars_cd = _make_calm_bars(16, 100.0)
    bars_cd.append({"date": "2026-10-26", "open": 100.0, "high": 100.5, "low": 93.5, "close": 94.0, "volume": 3_000_000})
    bars_cd.append({"date": "2026-10-27", "open": 94.2, "high": 96.0, "low": 93.8, "close": 95.5, "volume": 1_800_000})
    cd = evaluate_crash_halt("NVDA", bars_cd)
    assert cd["halt_active"] is False
    assert cd["cooldown_active"] is True

    # Reclaim >= 50% of crash body (open=95.5, close=97.6 >= 97.0) -> unlocks!
    bars_cd.append({"date": "2026-10-28", "open": 95.5, "high": 98.0, "low": 95.0, "close": 97.6, "volume": 2_200_000})
    unlocked = evaluate_crash_halt("NVDA", bars_cd)
    assert unlocked["halt_active"] is False
    assert unlocked["cooldown_active"] is False


# ---------------------------------------------------------------------------
# 4. LLM Hard Risk Lock & Post-Generation Safety Net
# ---------------------------------------------------------------------------


def test_llm_post_risk_safety_net_adversarial():
    lock = evaluate_llm_risk_lock(
        vix_regime={"hard_brake": True, "vix_spot": 31.2, "vix_term_ratio": 1.04},
    )
    assert lock["active"] is True

    # Un-negated aggressive call -> overridden with hard banner
    txt, overridden = apply_post_risk_safety_net(
        "估值具备吸引力，建议趁回调重仓抄底等待反弹 [E1]。",
        risk_lock_active=True,
        reasons=lock["reasons"],
    )
    assert overridden is True
    assert RISK_OVERRIDE_BANNER in txt

    # Negated phrasing -> NOT falsely flagged
    safe_txt, overridden_neg = apply_post_risk_safety_net(
        "当前波动剧烈，严禁重仓抄底，应保持观望 [E5]。",
        risk_lock_active=True,
        reasons=lock["reasons"],
    )
    assert overridden_neg is False
    assert RISK_OVERRIDE_BANNER not in safe_txt

    # Inactive risk lock -> untouched
    raw_txt, overridden_off = apply_post_risk_safety_net("果断抄底机会显现。", risk_lock_active=False)
    assert overridden_off is False
    assert raw_txt == "果断抄底机会显现。"


# ---------------------------------------------------------------------------
# 5. Mirror / Leveraged ETF Mutual Exclusion in RiskGuard
# ---------------------------------------------------------------------------


def test_risk_guard_mirror_etf_mutual_exclusion():
    assert find_mirror_conflicts("TQQQ", ["AAPL", "QQQ"]) == ["QQQ"]
    assert find_mirror_conflicts("QQQ", ["QQQ"]) == []  # adding to same symbol is allowed
    assert find_mirror_conflicts("SOXS", ["SOXL", "NVDA"]) == ["SOXL"]

    base_policy = {
        "execution_mode": "SEMI_AUTO",
        "kill_switch_active": False,
        "require_stop_loss": True,
        "max_risk_per_trade_pct": 2.0,
        "max_position_pct": 25.0,
        "max_gross_exposure_pct": 95.0,
        "max_daily_loss_pct": 5.0,
        "max_total_drawdown_pct": 10.0,
        "halve_drawdown_pct": 5.0,
        "max_orders_per_day": 10,
        "symbol_whitelist": [],
    }
    req_conflict = OrderRequest(
        client_order_id="test-mirror-1",
        symbol="TQQQ",
        market="us_equity",
        side="BUY",
        order_type="LIMIT",
        quantity=10,
        reference_price=60.0,
        limit_price=60.0,
        stop_loss_price=55.0,
    )
    res_block = RiskGuard.evaluate(
        order_req=req_conflict,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=base_policy,
        current_equity=100_000.0,
        held_symbols=["QQQ", "AAPL"],
    )
    assert res_block.allowed is False
    assert any(c.rule == "mirror_group_conflict" and not c.passed for c in res_block.checks)

    # Same symbol add-on passes mirror check
    req_same = OrderRequest(
        client_order_id="test-mirror-2",
        symbol="QQQ",
        market="us_equity",
        side="BUY",
        order_type="LIMIT",
        quantity=10,
        reference_price=500.0,
        limit_price=500.0,
        stop_loss_price=475.0,
    )
    res_ok = RiskGuard.evaluate(
        order_req=req_same,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=base_policy,
        current_equity=100_000.0,
        held_symbols=["QQQ"],
    )
    assert res_ok.allowed is True


# ---------------------------------------------------------------------------
# 6. Tiered Veto Enforcement (VETO_BLOCK vs REDUCE_HALF)
# ---------------------------------------------------------------------------


def test_tiered_veto_enforcement():
    # A) VIX backwardation -> VETO_BLOCK
    v1 = evaluate_trade_veto(
        symbol="NVDA",
        side="BUY",
        entry_price=120.0,
        stop_loss_price=112.0,
        take_profit_price=140.0,
        fundamentals={},
        news_items=[],
        market_regime={"vix_regime": {"hard_brake": True, "vix_spot": 31.0, "vix_term_ratio": 1.05}},
        enable_llm=False,
    )
    assert v1["decision"] == "VETO_BLOCK"
    assert any(r["rule"] == "VIX_BACKWARDATION_BRAKE" for r in v1["triggered_rules"])

    # B) Single-stock ATR crash halt -> VETO_BLOCK
    v2 = evaluate_trade_veto(
        symbol="NVDA",
        side="BUY",
        entry_price=94.5,
        stop_loss_price=90.0,
        fundamentals={},
        news_items=[],
        crash_halt={"halt_active": True, "cooldown_active": False, "reason": "暴跌熔断测试"},
        enable_llm=False,
    )
    assert v2["decision"] == "VETO_BLOCK"
    assert any(r["rule"] == "ATR_CRASH_HALT" for r in v2["triggered_rules"])

    # C) Macro 15m blackout -> VETO_BLOCK; upcoming 35m warning -> ALLOW with devil's advocate
    v3 = evaluate_trade_veto(
        symbol="AAPL",
        side="BUY",
        entry_price=200.0,
        stop_loss_price=190.0,
        take_profit_price=225.0,
        fundamentals={},
        news_items=[],
        macro_calendar={"blackout_active": True, "banner_zh": "CPI 发布前 10 分钟黑窗"},
        enable_llm=False,
    )
    assert v3["decision"] == "VETO_BLOCK"
    assert any(r["rule"] == "MACRO_EVENT_15M_BLACKOUT" for r in v3["triggered_rules"])

    v3_warn = evaluate_trade_veto(
        symbol="AAPL",
        side="BUY",
        entry_price=200.0,
        stop_loss_price=190.0,
        take_profit_price=225.0,
        fundamentals={},
        news_items=[],
        macro_calendar={"blackout_active": False, "upcoming_warning": True, "banner_zh": "CPI 将于 35 分钟后公布"},
        enable_llm=False,
    )
    assert v3_warn["decision"] == "ALLOW"
    assert any("CPI 将于 35 分钟后公布" in d for d in v3_warn["devils_advocate"])

    # D) Cross-market liquidity 1 factor -> REDUCE_HALF; 2+ factors -> REDUCE_HALF + force_human_confirm
    v4_one = evaluate_trade_veto(
        symbol="MSFT",
        side="BUY",
        entry_price=410.0,
        stop_loss_price=390.0,
        take_profit_price=450.0,
        fundamentals={},
        news_items=[],
        market_regime={
            "vix_regime": {"hard_brake": False, "state": "CALM_CONTANGO"},
            "cross_market_liquidity": {"stress_level": "warn", "stress_count": 1, "stress_flags": ["信用利差走阔 (HYG/IEF)"]},
        },
        enable_llm=False,
    )
    assert v4_one["decision"] == "REDUCE_HALF"
    assert v4_one["force_human_confirm"] is False

    v4_two = evaluate_trade_veto(
        symbol="MSFT",
        side="BUY",
        entry_price=410.0,
        stop_loss_price=390.0,
        take_profit_price=450.0,
        fundamentals={},
        news_items=[],
        market_regime={
            "vix_regime": {"hard_brake": False, "state": "CALM_CONTANGO"},
            "cross_market_liquidity": {
                "stress_level": "danger",
                "stress_count": 2,
                "stress_flags": ["信用利差走阔 (HYG/IEF)", "美元急升收紧 (DXY)"],
            },
        },
        enable_llm=False,
    )
    assert v4_two["decision"] == "REDUCE_HALF"
    assert v4_two["force_human_confirm"] is True

    # E) SELL exit always allowed even under all alarms
    v_sell = evaluate_trade_veto(
        symbol="NVDA",
        side="SELL",
        fundamentals={},
        news_items=[],
        market_regime={"vix_regime": {"hard_brake": True}},
        macro_calendar={"blackout_active": True},
        enable_llm=False,
    )
    assert v_sell["decision"] == "ALLOW"


# ---------------------------------------------------------------------------
# 7. Zero-Lookahead Signal Verification Ledger
# ---------------------------------------------------------------------------


def test_signal_ledger_zero_lookahead_backfill_and_separated_stats():
    t0 = datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc)
    rec1 = record_signal_event(
        dedupe_key="test:nvda:long:1",
        source="PRICE_ALERT",
        signal_type="PRICE_ABOVE",
        direction="LONG",
        symbol="NVDA",
        title="NVDA 上破 $100",
        entry_price=100.0,
        reference_level=100.0,
        triggered_at=t0,
    )
    # Idempotent duplicate
    rec1_dup = record_signal_event(
        dedupe_key="test:nvda:long:1",
        source="PRICE_ALERT",
        signal_type="PRICE_ABOVE",
        direction="LONG",
        symbol="NVDA",
        title="NVDA 上破 $100",
        entry_price=100.0,
        triggered_at=t0,
    )
    assert rec1 is not None and rec1_dup is not None
    assert rec1["id"] == rec1_dup["id"]

    record_signal_event(
        dedupe_key="test:tsla:def:1",
        source="SMA_ALERT",
        signal_type="SMA_BELOW",
        direction="BEAR_DEFENSE",
        symbol="TSLA",
        title="TSLA 跌破 MA50",
        entry_price=200.0,
        triggered_at=t0,
    )

    nvda_bars = [
        {"date": "2026-11-02", "open": 99, "high": 103, "low": 98, "close": 102.0},   # EOD +2%
        {"date": "2026-11-03", "open": 102, "high": 105, "low": 101, "close": 104.0}, # T+1
        {"date": "2026-11-04", "open": 104, "high": 106, "low": 103, "close": 105.0}, # T+2
        {"date": "2026-11-05", "open": 105, "high": 109, "low": 104, "close": 108.0}, # T+3 +8%
        {"date": "2026-11-06", "open": 108, "high": 110, "low": 106, "close": 107.0}, # T+4
        {"date": "2026-11-09", "open": 107, "high": 112, "low": 106, "close": 110.0}, # T+5 +10%
    ]
    tsla_bars = [
        {"date": "2026-11-02", "open": 201, "high": 202, "low": 195, "close": 198.0}, # EOD -1%, low -2.5%
        {"date": "2026-11-03", "open": 198, "high": 199, "low": 192, "close": 194.0}, # T+1
        {"date": "2026-11-04", "open": 194, "high": 196, "low": 190, "close": 192.0}, # T+2
        {"date": "2026-11-05", "open": 192, "high": 195, "low": 188, "close": 190.0}, # T+3 -5%
        {"date": "2026-11-06", "open": 190, "high": 192, "low": 186, "close": 188.0}, # T+4
        {"date": "2026-11-09", "open": 188, "high": 191, "low": 185, "close": 186.0}, # T+5 -7%
    ]
    bars_map = {"NVDA": nvda_bars, "TSLA": tsla_bars}

    # Zero-lookahead check: as_of_date = 2026-11-03 -> only EOD settles, T+3 and T+5 MUST remain None!
    st_early = backfill_open_signals(as_of_date=date(2026, 11, 3), bars_fetcher=lambda s: bars_map[s])
    assert st_early["updated"] == 2
    assert st_early["completed"] == 0
    s_early = get_signal_ledger_summary(days=365)
    nvda_early = next(x for x in s_early["items"] if x["symbol"] == "NVDA")
    assert nvda_early["ret_eod_pct"] == 2.0
    assert nvda_early["ret_t3_pct"] is None
    assert nvda_early["ret_t5_pct"] is None
    assert nvda_early["status"] == "PARTIAL"

    # Full settlement after 2026-11-09 -> T+3, T+5, MAE, MFE populated and marked COMPLETE
    st_full = backfill_open_signals(as_of_date=date(2026, 11, 10), bars_fetcher=lambda s: bars_map[s])
    assert st_full["completed"] == 2
    summary = get_signal_ledger_summary(days=365)
    assert summary["long_stats"]["settled"] == 1
    assert summary["long_stats"]["win_rate_pct"] is None
    assert summary["long_stats"]["win_rate_sample_sufficient"] is False
    assert summary["long_stats"]["min_win_rate_samples"] == 10
    assert summary["long_stats"]["avg_t3_pct"] == 8.0
    assert summary["long_stats"]["avg_t5_pct"] == 10.0
    assert summary["defense_stats"]["settled"] == 1
    assert summary["defense_stats"]["effectiveness_pct"] is None
    assert summary["defense_stats"]["effectiveness_sample_sufficient"] is False
    assert summary["defense_stats"]["min_win_rate_samples"] == 10
    assert summary["defense_stats"]["avg_t3_pct"] == -5.0

    # BEAR_DEFENSE MAE <= -1% counts as effective interception even if EOD bounced flat
    settled, hit, _, _ = evaluate_signal_hit("BEAR_DEFENSE", 0.5, None, None, -1.8)
    assert settled is True and hit is True


# ---------------------------------------------------------------------------
# 8. Split Guard Self-Healing & False Stop-Loss Alert Suppression
# ---------------------------------------------------------------------------


def test_split_guard_heal_and_unhealed_stop_loss_suppression(monkeypatch):
    assert match_standard_split_factor(8.05) == 8.0
    assert match_standard_split_factor(0.101) == 0.1

    # Confirmed 1-for-8 split heals prior bars
    raw_bars = [
        {"date": "2026-10-01", "open": 800.0, "high": 816.0, "low": 792.0, "close": 808.0, "volume": 100_000},
        {"date": "2026-10-02", "open": 808.0, "high": 824.0, "low": 800.0, "close": 800.0, "volume": 120_000},
        {"date": "2026-10-05", "open": 100.0, "high": 103.0, "low": 99.0, "close": 101.0, "volume": 900_000},
    ]
    healed, meta = detect_and_heal_bars("SNDK", "us_equity", raw_bars, confirmed_split_factor=8.0)
    assert meta["split_detected"] is True
    assert meta["split_healed"] is True
    assert meta["split_factor"] == 8.0
    assert meta["healed_bars"] == 2
    assert healed[0]["close"] == pytest.approx(101.0)
    assert healed[0]["volume"] == 800_000
    assert healed[2]["close"] == 101.0  # post-split bar untouched

    # Unconfirmed -55% jump -> NEVER corrupts bars, flags split_suspect_unhealed=True
    unverified_bars = [
        {"date": "2026-10-01", "open": 100.0, "high": 102.0, "low": 99.0, "close": 100.0, "volume": 100_000},
        {"date": "2026-10-02", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 100_000},
        {"date": "2026-10-05", "open": 45.0, "high": 46.0, "low": 44.0, "close": 45.0, "volume": 200_000},
    ]
    kept, meta_u = detect_and_heal_bars("XYZ", "us_equity", unverified_bars, allow_network_lookup=False)
    assert meta_u["split_healed"] is False
    assert meta_u["split_suspect_unhealed"] is True
    assert kept[0]["close"] == 100.0

    # False BELOW stop-loss alert is suppressed when gateway provenance flags split_suspect_unhealed
    monkeypatch.setattr("services.price_alerts._fetch_live_price_and_sma", lambda sym, sma, force_refresh=False: (45.0, None))
    monkeypatch.setattr(
        "services.price_alerts.gateway.get_bars_with_provenance",
        lambda sym, **kw: (unverified_bars, {"split_guard": {"split_suspect_unhealed": True}}),
    )
    create_price_alert(symbol="XYZ", target_type="PRICE", condition="BELOW", target_price=80.0, notify_webhook=False)
    chk = check_all_price_alerts()
    assert chk["triggered_count"] == 0


# ---------------------------------------------------------------------------
# 9. Options Anomaly Wall & Directional Dollar PCR & Expected Move
# ---------------------------------------------------------------------------


def test_options_wall_directional_pcr_expected_move_and_non_us_skip():
    # Select Friday weekly in 2-11 day window over late-day 0DTE
    ref_et = datetime(2026, 11, 2, 15, 50, tzinfo=timezone(timedelta(hours=-5)))  # Monday 15:50 ET
    exp = select_main_expiration(["2026-11-02", "2026-11-06", "2026-11-13"], now_et=ref_et)
    assert exp == "2026-11-06"

    calls = [
        # Deep ITM synthetic roll (strike < 0.975*100) -> filtered out from directional dollar PCR
        {"strike": 70.0, "volume": 5000, "openInterest": 5000, "lastPrice": 30.5, "impliedVolatility": 0.4},
        # Penny lottery contract (< $0.05) -> filtered out
        {"strike": 140.0, "volume": 9000, "openInterest": 1000, "lastPrice": 0.02, "impliedVolatility": 0.6},
        # ATM call
        {"strike": 100.0, "volume": 800, "openInterest": 2000, "lastPrice": 3.5, "impliedVolatility": 0.42},
        # Strong unusual OTM call wall (vol > 1.2*OI)
        {"strike": 105.0, "volume": 3000, "openInterest": 1000, "lastPrice": 1.8, "impliedVolatility": 0.40},
    ]
    puts = [
        {"strike": 100.0, "volume": 500, "openInterest": 1500, "lastPrice": 3.5, "impliedVolatility": 0.46},
        {"strike": 95.0, "volume": 900, "openInterest": 800, "lastPrice": 1.2, "impliedVolatility": 0.48},
    ]
    res = analyze_options_chain("NVDA", "2026-11-06", calls, puts, spot_price=100.0, today_et=date(2026, 11, 2))
    assert res["available"] is True
    assert res["call_wall"]["strike"] == 105.0
    assert res["call_wall"]["unusual_opening"] is True
    assert res["put_wall"]["strike"] == 100.0
    # ATM Straddle = 3.5 + 3.5 = 7.0 -> Expected move = 7.0 * 0.85 = 5.95% -> 6.0%
    assert res["expected_move_pct"] == 6.0
    assert res["expected_low"] == 94.0
    assert res["expected_high"] == 106.0
    assert res["atm_iv_pct"] == 44.0
    assert res["sentiment"] == "BULLISH"

    # Inverse ETF semantic inversion (SQQQ heavy calls = hedging bearish market)
    inv_res = analyze_options_chain("SQQQ", "2026-11-06", calls, puts, spot_price=100.0, today_et=date(2026, 11, 2))
    assert inv_res["is_inverse_etf"] is True
    assert inv_res["sentiment"] == "HEDGE_BEARISH_MARKET"

    # Non-US symbols gracefully unsupported
    hk = get_options_wall("0700.HK")
    cn = get_options_wall("600519.SH")
    btc = get_options_wall("BTC-USDT")
    assert hk["supported"] is False and hk["available"] is False
    assert cn["supported"] is False and cn["available"] is False
    assert btc["supported"] is False and btc["available"] is False


# ---------------------------------------------------------------------------
# 10. US Macro Calendar Parser & Blackout Boundaries
# ---------------------------------------------------------------------------


def test_macro_calendar_parsing_and_blackout_boundaries():
    raw = [
        {"title": "Core CPI m/m", "country": "USD", "impact": "High", "date": "2026-11-12T13:30:00Z", "forecast": "0.3%", "previous": "0.3%"},
        {"title": "Crude Oil Inventories", "country": "USD", "impact": "Low", "date": "2026-11-12T15:30:00Z"},
        {"title": "German CPI", "country": "EUR", "impact": "High", "date": "2026-11-12T07:00:00Z"},
        {"title": "Federal Funds Rate", "country": "USD", "impact": "High", "date": "2026-11-13T19:00:00Z", "forecast": "4.50%"},
    ]
    parsed = parse_forexfactory_events(raw)
    assert len(parsed) == 2
    assert [e["event_code"] for e in parsed] == ["CORE_CPI", "FOMC"]

    # T-10m -> inside blackout
    s_in = evaluate_macro_blackout(parsed, now_utc=datetime(2026, 11, 12, 13, 20, tzinfo=timezone.utc))
    assert s_in["blackout_active"] is True
    assert s_in["upcoming_warning"] is False

    # T+4m (just released) -> still inside 5m post-release whipsaw blackout
    s_post = evaluate_macro_blackout(parsed, now_utc=datetime(2026, 11, 12, 13, 34, tzinfo=timezone.utc))
    assert s_post["blackout_active"] is True

    # T-30m -> warning only, not blackout
    s_warn = evaluate_macro_blackout(parsed, now_utc=datetime(2026, 11, 12, 13, 0, tzinfo=timezone.utc))
    assert s_warn["blackout_active"] is False
    assert s_warn["upcoming_warning"] is True

    # T-90m -> clear
    s_clear = evaluate_macro_blackout(parsed, now_utc=datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc))
    assert s_clear["blackout_active"] is False
    assert s_clear["upcoming_warning"] is False


# ---------------------------------------------------------------------------
# 11. FastAPI Endpoints Smoke Test (Fully Offline Injected)
# ---------------------------------------------------------------------------


def test_radar_v33_api_endpoints_offline(monkeypatch):
    ds = _seq_dates(10)
    mock_series: Dict[str, List[Tuple[str, float]]] = {
        "^VIX": list(zip(ds, [16.0] * 10)),
        "^VIX3M": list(zip(ds, [19.0] * 10)),
        "^VXN": list(zip(ds, [20.0] * 10)),
        "^VVIX": list(zip(ds, [90.0] * 10)),
        "HYG": list(zip(ds, [80.0] * 10)),
        "IEF": list(zip(ds, [95.0] * 10)),
        "DX-Y.NYB": list(zip(ds, [100.0] * 10)),
        "JPY=X": list(zip(ds, [150.0] * 10)),
    }
    set_series_fetcher(lambda syms: {s: mock_series.get(s, []) for s in syms})
    set_quote_change_fetcher(lambda syms: {s: 0.2 for s in syms})
    set_macro_calendar_fetcher(
        lambda: [{"title": "Non-Farm Employment Change", "country": "USD", "impact": "High", "date": "2026-12-04T13:30:00Z"}]
    )
    set_options_chain_fetcher(
        lambda sym: (
            "2026-11-27",
            150.0,
            [{"strike": 150.0, "volume": 1000, "openInterest": 500, "lastPrice": 5.0, "impliedVolatility": 0.45}],
            [{"strike": 150.0, "volume": 700, "openInterest": 600, "lastPrice": 4.8, "impliedVolatility": 0.47}],
        )
    )
    monkeypatch.setattr("api.market.gateway.get_quote", lambda sym, **kw: {"price": 150.0, "change_percent": 0.5, "high": 151.0, "quality_status": "LIVE"})
    monkeypatch.setattr("api.market.gateway.get_bars_with_provenance", lambda sym, **kw: (_make_calm_bars(15, 150.0), {"split_guard": {"split_detected": False}}))

    client = TestClient(app)

    r_reg = client.get("/api/market/regime")
    assert r_reg.status_code == 200
    body_reg = r_reg.json()
    assert body_reg["vix_regime"]["state"] == "CALM_CONTANGO"
    assert body_reg["cross_market_liquidity"]["stress_level"] == "calm"
    assert body_reg["macro_calendar"]["available"] is True

    r_opt = client.get("/api/market/options/NVDA")
    assert r_opt.status_code == 200
    assert r_opt.json()["available"] is True
    assert r_opt.json()["expected_move_pct"] is not None

    r_opt_hk = client.get("/api/market/options/0700.HK")
    assert r_opt_hk.status_code == 200
    assert r_opt_hk.json()["supported"] is False

    r_cal = client.get("/api/market/macro-calendar")
    assert r_cal.status_code == 200
    assert len(r_cal.json()["events"]) == 1

    r_guard = client.get("/api/market/guards/NVDA")
    assert r_guard.status_code == 200
    assert r_guard.json()["crash_halt"]["halt_active"] is False

    r_led = client.get("/api/signals/ledger")
    assert r_led.status_code == 200
    assert "long_stats" in r_led.json() and "defense_stats" in r_led.json()

    r_bf = client.post("/api/signals/ledger/backfill")
    assert r_bf.status_code == 200
    assert "backfill" in r_bf.json()
