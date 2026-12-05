"""`v4.4.0` Full-Site UX & Data Reliability Backend Contract Suite (`P0-01..P3-02` / `T01..T26`).

Verifies all backend reliability, data hygiene, calendar accuracy, entity relevance, causal Chanlun,
ML quality gates, backtest applicability & visitor trial isolation, and controlled mocked email/monitor
state machines (strictly zero real outbound emails/webhooks sent per Section 8.2 safety boundary).
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backtest.engine import get_available_strategies
from backtest.gate import BacktestGate
from config import settings
from data_gateway.providers import normalize_yf_dividend_yield
from database import init_db
from decision.daily_report import generate_daily_report
from intelligence.news_service import classify_symbol_relation, score_news_item
from main import app
from ml.predictor_5y import evaluate_model_quality_gate
from ml.spacetime_15d import compute_15d_spacetime_projection
from scoring.investment import InvestmentScorer
from scoring.risk import RiskScorer
from sentinel.email_providers import classify_delivery_stage
from services.market_calendar import get_all_live_market_sessions, get_live_market_session
from strategy_lab.registry import build_6_stage_promotion_summary, get_cumulative_trials
from trend.chanlun import analyze_chanlun, compute_chanlun_signal_event_study, predict_pending_signals


def _synthetic_bars(n: int = 320, *, seed: int = 44, base: float = 100.0) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    px = base
    start = datetime(2024, 1, 2)
    out: List[Dict[str, Any]] = []
    for i in range(n):
        dt = start + timedelta(days=i)
        cyc = 0.016 * math.sin(2.0 * math.pi * i / 22.0)
        eps = float(rng.normal(0.0, 0.006))
        op = px * (1.0 + 0.2 * eps)
        cl = max(8.0, px * (1.0 + 0.0008 + cyc + eps))
        hi = max(op, cl) * 1.012
        lo = min(op, cl) * 0.988
        vol = 3_000_000.0 * (1.0 + 0.35 * abs(math.sin(i / 5.0)))
        out.append(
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
        px = cl
    return out


def test_t01_t03_t16_public_health_reachability_and_visitor_rbac_guards(monkeypatch: pytest.MonkeyPatch):
    init_db()
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", "v44-unit-secret-token")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "v44-unit-secret-token", raising=False)

    # Visitor requests via Next.js BFF carry X-QuantPilot-Service-Secret WITHOUT X-QuantPilot-User-Role: admin
    visitor_headers = {"X-QuantPilot-Service-Secret": "v44-unit-secret-token"}
    admin_headers = {
        "X-QuantPilot-Service-Secret": "v44-unit-secret-token",
        "X-QuantPilot-User-Role": "admin",
    }
    client = TestClient(app)

    # 0. Raw port access without BFF service secret is blocked (401 GATEWAY_REQUIRED)
    assert client.get("/api/settings/health").status_code == 401

    # 1. Public /api/settings/health succeeds for Visitor, reports canonical VERSION, and leaks ZERO local DSN/paths
    r_health = client.get("/api/settings/health", headers=visitor_headers)
    assert r_health.status_code == 200
    h = r_health.json()
    expected_version = (BACKEND_DIR.parent / "VERSION").read_text(encoding="utf-8").strip()
    assert h["version"] == expected_version
    raw_dump = str(h)
    assert "sqlite:///" not in raw_dump
    assert "/home/" not in raw_dump

    # 2. Public /api/settings/reachability returns 3-stage probe without exposing filesystem paths
    r_reach = client.get("/api/settings/reachability", headers=visitor_headers)
    assert r_reach.status_code == 200
    rc = r_reach.json()
    assert rc["status"] == "REACHABLE"
    assert "stages_ms" in rc and "capabilities" in rc
    assert "/home/" not in str(rc)

    # 3. Visitor weekly-digest read succeeds, but force_regenerate=true is blocked with 403
    r_wd_pub = client.get(
        "/api/signals/weekly-digest",
        params={"force_regenerate": "false"},
        headers=visitor_headers,
    )
    assert r_wd_pub.status_code == 200
    r_wd_forbid = client.get(
        "/api/signals/weekly-digest",
        params={"force_regenerate": "true"},
        headers=visitor_headers,
    )
    assert r_wd_forbid.status_code == 403

    # 4. Visitor ablation ?refresh=true is blocked with 403
    r_abl_forbid = client.get(
        "/api/predictions/ablation",
        params={"refresh": "true"},
        headers=visitor_headers,
    )
    assert r_abl_forbid.status_code == 403

    # 5. Visitor private trading endpoints are strictly 403 while on-chain spot risk check is public 200
    assert client.get("/api/trading/accounts", headers=visitor_headers).status_code == 403
    assert client.get("/api/trading/accounts", headers=admin_headers).status_code == 200
    assert client.get("/api/trading/onchain/assets", headers=visitor_headers).status_code == 200


def test_t17_live_exchange_calendars_holidays_lunch_early_close_and_crypto_24x7():
    # US Christmas Day -> CLOSED + holiday
    us_xmas = get_live_market_session("US", datetime(2025, 12, 25, 15, 0, tzinfo=timezone.utc))
    assert us_xmas["status"] == "CLOSED"
    assert us_xmas["is_holiday"] is True
    assert us_xmas["calendar_mode"] == "exchange_calendars"

    # US Black Friday (day after Thanksgiving: 2025-11-28) -> early close at 13:00 ET (18:00 UTC)
    us_bf_open = get_live_market_session("US", datetime(2025, 11, 28, 16, 0, tzinfo=timezone.utc))
    assert us_bf_open["is_open"] is True
    assert us_bf_open["is_early_close"] is True
    assert us_bf_open["regular_close_local"] == "13:00"

    us_bf_after = get_live_market_session("US", datetime(2025, 11, 28, 19, 0, tzinfo=timezone.utc))
    assert us_bf_after["is_open"] is False

    # A-share (12:00 BJT = 04:00 UTC) & HKEX (12:30 HKT = 04:30 UTC) weekday lunch breaks
    cn_lunch = get_live_market_session("CN", datetime(2025, 11, 26, 4, 0, tzinfo=timezone.utc))
    assert cn_lunch["status"] == "LUNCH_BREAK"
    assert cn_lunch["is_open"] is False

    hk_lunch = get_live_market_session("HK", datetime(2025, 11, 26, 4, 30, tzinfo=timezone.utc))
    assert hk_lunch["status"] == "LUNCH_BREAK"
    assert hk_lunch["is_open"] is False

    # Crypto -> 7x24 continuous OPEN even on Christmas
    crypto = get_live_market_session("CRYPTO", datetime(2025, 12, 25, 15, 0, tzinfo=timezone.utc))
    assert crypto["status"] == "OPEN"
    assert crypto["is_open"] is True
    assert crypto["calendar_mode"] == "24x7"

    all_sess = get_all_live_market_sessions(datetime(2025, 11, 26, 15, 0, tzinfo=timezone.utc))
    codes = {s["market_code"] for s in all_sess}
    assert {"US", "HK", "CN", "CRYPTO"}.issubset(codes)


def test_t04_t07_t18_t20_dividend_yield_pb_pe_guards_crypto_scoring_and_screener_universe(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", "")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "", raising=False)

    # 1. yfinance percentage-vs-decimal dividendYield bug (0.67 meaning 0.67%, NOT 67%!)
    dy_nvda_like = normalize_yf_dividend_yield(
        {"dividendYield": 0.67, "trailingAnnualDividendRate": 0.68},
        fallback_price=100.0,
    )
    assert dy_nvda_like == pytest.approx(0.0067, rel=1e-2)

    dy_normal_dec = normalize_yf_dividend_yield({"dividendYield": 0.0245})
    assert dy_normal_dec == pytest.approx(0.0245, rel=1e-3)

    # 2. Negative PB (insolvent / negative book equity) MUST NOT receive high cheap-valuation score
    neg_pb_val = InvestmentScorer.evaluate(
        "DISTRESSED",
        {"price": 10.0, "pe_ratio": -12.0},
        fundamentals={
            "symbol": "DISTRESSED",
            "pe_ratio": -12.0,
            "pb_ratio": -3.5,
            "roe": -0.25,
            "revenue_growth": -0.10,
            "dividend_yield": 0.0,
        },
    )
    pos_pb_val = InvestmentScorer.evaluate(
        "HEALTHY",
        {"price": 50.0, "pe_ratio": 14.0},
        fundamentals={
            "symbol": "HEALTHY",
            "pe_ratio": 14.0,
            "pb_ratio": 1.8,
            "roe": 0.22,
            "revenue_growth": 0.18,
            "dividend_yield": 0.025,
        },
    )
    assert neg_pb_val["score"] < pos_pb_val["score"]

    # 3. Crypto risk profile re-weights corporate leverage/valuation pillars cleanly instead of fake 50/100
    bars = _synthetic_bars(180, seed=7, base=65000.0)
    crypto_risk = RiskScorer.evaluate(
        "BTC-USDT",
        {"price": 65000.0, "market": "crypto"},
        bars,
        fundamentals={"symbol": "BTC-USDT", "market": "crypto"},
    )
    raw_risk_str = str(crypto_risk)
    assert "权重已自动归零" in raw_risk_str or "NOT_APPLICABLE_CRYPTO" in raw_risk_str

    # 4. Screener universe endpoint exposes multi-market pools + themes + capability flags
    client = TestClient(app)
    r_univ = client.get("/api/screener/universe")
    assert r_univ.status_code == 200
    u = r_univ.json()
    assert "markets" in u and "themes" in u and "capabilities" in u
    market_keys = {m["id"] if isinstance(m, dict) else m for m in u["markets"]}
    assert {"US", "CN", "HK", "CRYPTO"}.issubset(market_keys)


def test_t19_entity_level_news_relevance_blocks_pacsun_false_positives():
    # 1. Completely unrelated PacSun retail story MUST NOT match NVDA
    rel_unrel, _ = classify_symbol_relation(
        "NVDA",
        "PacSun launches new summer denim collection across US malls",
        "Apparel retailer PacSun reported strong back-to-school foot traffic.",
        [],
    )
    assert rel_unrel in ("UNVERIFIED", "UNRELATED")
    scored_unrel = score_news_item(
        {
            "title": "PacSun launches new summer denim collection across US malls",
            "summary": "Apparel retailer PacSun reported strong back-to-school foot traffic.",
            "related_symbols": [],
        },
        watchlist_set=set(),
        holding_set=set(),
        target_symbol="NVDA",
    )
    assert scored_unrel["relevance_score"] <= 2

    # 2. Even if upstream feed loosely tags ["NVDA"] without mentioning Nvidia in text, cap <= 4 SECTOR_INDIRECT
    rel_ind, _ = classify_symbol_relation(
        "NVDA",
        "PacSun partners with cloud vendor on store inventory analytics",
        "Retailer modernizes warehouse tracking.",
        ["NVDA"],
    )
    assert rel_ind == "SECTOR_INDIRECT"
    scored_ind = score_news_item(
        {
            "title": "PacSun partners with cloud vendor on store inventory analytics",
            "summary": "Retailer modernizes warehouse tracking.",
            "related_symbols": ["NVDA"],
        },
        watchlist_set=set(),
        holding_set=set(),
        target_symbol="NVDA",
    )
    assert scored_ind["relevance_score"] <= 4

    # 3. Genuine NVIDIA headline receives DIRECT_ENTITY & high relevance
    rel_dir, _ = classify_symbol_relation(
        "NVDA",
        "NVIDIA Blackwell GB200 data center shipments beat guidance",
        "NVIDIA Corp raised Q4 revenue outlook on hyperscaler AI GPU demand.",
        ["NVDA"],
    )
    assert rel_dir == "DIRECT_ENTITY"
    scored_dir = score_news_item(
        {
            "title": "NVIDIA Blackwell GB200 data center shipments beat guidance",
            "summary": "NVIDIA Corp raised Q4 revenue outlook on hyperscaler AI GPU demand.",
            "related_symbols": ["NVDA"],
        },
        watchlist_set={"NVDA"},
        holding_set=set(),
        target_symbol="NVDA",
    )
    assert scored_dir["relevance_score"] >= 7


def test_t10_chanlun_3s_stop_direction_above_zd_and_causal_next_open_event_study():
    from trend.chanlun import resolve_chanlun_config

    bars = _synthetic_bars(240, seed=19, base=100.0)
    cl = analyze_chanlun(bars)

    # Event study must strictly execute at post-confirmation NEXT_OPEN (zero same-bar close lookahead)
    ev = cl.get("signal_stats") or compute_chanlun_signal_event_study(
        bars, cl.get("signals", []), cl.get("fractals", [])
    )
    assert ev["entry_basis"] == "POST_CONFIRMATION_NEXT_OPEN"

    # Construct a deterministic Zhongshu [ZD=95, ZG=105] where spot broke down to 88 and rebounds to 92.4 -> 3S candidate
    zs = [
        {
            "index": 1,
            "label": "ZS#1",
            "zd": 95.0,
            "zg": 105.0,
            "dd": 93.0,
            "gg": 107.0,
            "start_idx": 10,
            "end_idx": 40,
            "stroke_count": 3,
        }
    ]
    raw_bear_bars = bars[:60] + [
        {"date": "2024-04-01", "time": "2024-04-01", "open": 96.0, "high": 96.5, "low": 87.5, "close": 88.0, "volume": 4e6, "is_closed": True},
        {"date": "2024-04-02", "time": "2024-04-02", "open": 88.2, "high": 92.8, "low": 88.0, "close": 92.4, "volume": 3.5e6, "is_closed": True},
    ]
    bear_bars = [{**b, "idx": idx_i} for idx_i, b in enumerate(raw_bear_bars)]
    strokes = [
        {"start_idx": 35, "end_idx": 61, "direction": "DOWN", "start_price": 104.0, "end_price": 88.0, "high": 104.0, "low": 88.0, "confirmed": True},
    ]
    pending = predict_pending_signals(
        bars=bear_bars,
        confirmed_strokes=strokes,
        all_strokes=strokes,
        zhongshu_list=zs,
        signals=[],
        atrs=[1.5] * len(bear_bars),
        cfg=resolve_chanlun_config(None),
    )
    s3_list = [p for p in pending if p.get("code") == "3S"]
    assert len(s3_list) >= 1
    s3 = s3_list[0]
    # 3S (bearish third sell) invalidation stop MUST be ABOVE ZD (95.0), NEVER below trigger/spot!
    assert s3["stop_ref"] > 95.0
    assert s3["stop_ref"] > s3["trigger_price"]
    assert s3["stop_price_delta_pct"] > 0


def test_t11_ml_non_overlapping_knn_analogs_and_quality_gate():
    bars = _synthetic_bars(420, seed=88, base=150.0)
    proj = compute_15d_spacetime_projection(bars, symbol="NVDA", horizon_days=15)
    assert proj["available"] is True
    analogs = proj.get("analog_windows") or proj.get("analogs") or []
    if len(analogs) >= 2 and "end_idx" in analogs[0]:
        idxs = sorted(int(a["end_idx"]) for a in analogs)
        for a_i, b_i in zip(idxs, idxs[1:]):
            assert (b_i - a_i) >= 15

    weak = evaluate_model_quality_gate(
        {"long_roc_auc": 0.504, "short_roc_auc": 0.498, "long_brier_score": 0.245, "oos_samples": 380}
    )
    assert weak["passed"] is False
    assert weak["allow_point_extrapolation"] is False
    assert weak["status"] == "WEAK_EDGE"

    strong = evaluate_model_quality_gate(
        {"long_roc_auc": 0.585, "short_roc_auc": 0.572, "long_brier_score": 0.205, "oos_samples": 450}
    )
    assert strong["passed"] is True
    assert strong["allow_point_extrapolation"] is True
    assert strong["status"] == "VERIFIED"


def test_t12_t13_t14_backtest_applicability_gate_self_benchmark_visitor_trial_isolation_and_6stage(
    monkeypatch: pytest.MonkeyPatch,
):
    bars = _synthetic_bars(280, seed=123, base=42000.0)
    strats = get_available_strategies()

    # 1. PEAD earnings drift is equity-only -> blocked on CRYPTO (BTC-USDT)
    pead_meta = strats["pead_earnings_drift"]
    g_pead_crypto = BacktestGate.validate(
        symbol="BTC-USDT",
        bars=bars,
        initial_capital=100_000.0,
        strategy_name="pead_earnings_drift",
        applicable_markets=pead_meta.get("applicable_markets"),
        supported_intervals=pead_meta.get("supported_intervals"),
        interval="1d",
    )
    assert g_pead_crypto.passed is False

    # 2. Crypto funding/liquidity strategy is crypto-only -> blocked on US equity (AAPL)
    cf_meta = strats["crypto_funding_liquidity"]
    g_cf_us = BacktestGate.validate(
        symbol="AAPL",
        bars=bars,
        initial_capital=100_000.0,
        strategy_name="crypto_funding_liquidity",
        applicable_markets=cf_meta.get("applicable_markets"),
        supported_intervals=cf_meta.get("supported_intervals"),
        interval="1d",
    )
    assert g_cf_us.passed is False

    # 3. Visitor backtest with SELF_BUY_AND_HOLD does NOT inflate formal DSR cumulative trials N!
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", "v44-visitor-isolation-key")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "v44-visitor-isolation-key", raising=False)
    visitor_headers = {"X-QuantPilot-Service-Secret": "v44-visitor-isolation-key"}

    import api.backtest as bt_api

    monkeypatch.setattr(bt_api.gateway, "get_historical_bars", lambda *a, **kw: bars)

    n_before = get_cumulative_trials("ma_trend_cross")
    client = TestClient(app)
    resp = client.post(
        "/api/backtest/run",
        headers=visitor_headers,
        json={
            "symbol": "BTC-USDT",
            "strategy": "ma_trend_cross",
            "benchmark": "SELF_BUY_AND_HOLD",
            "initial_capital": 100000,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("benchmark_mode") == "SELF_BUY_AND_HOLD"
    assert "research_verdict" in data
    n_after = get_cumulative_trials("ma_trend_cross")
    assert n_after == n_before

    # 4. 6-stage summary cleanly aggregates 12-stage checklist
    dummy_stages = [
        {"index": i, "key": f"s{i}", "status": "PASS" if i <= 10 else "PENDING", "detail": "ok"}
        for i in range(1, 13)
    ]
    six = build_6_stage_promotion_summary(dummy_stages)
    assert len(six) == 6
    assert six[0]["status"] == "PASS"
    assert six[-1]["status"] == "PENDING"


def test_t24_t25_delivery_stage_machine_and_data_outage_report_honesty(monkeypatch: pytest.MonkeyPatch):
    # 1. Explicit 7-state delivery_stage classification (ZERO real emails sent!)
    assert classify_delivery_stage("GENERATED_ONLY")["delivery_stage"] == "GENERATED_ONLY"
    assert classify_delivery_stage("NOT_CONFIGURED")["delivery_stage"] == "NOT_CONFIGURED"
    assert classify_delivery_stage("PENDING", is_stale_pending=False)["delivery_stage"] == "PENDING"
    assert classify_delivery_stage("PENDING", is_stale_pending=True)["delivery_stage"] == "TIMEOUT"
    assert classify_delivery_stage("SENT", provider_message_id="re_12345")["delivery_stage"] == "LEGACY_SENT_UNVERIFIED"
    assert classify_delivery_stage("SENT", provider_message_id="delivered:re_12345")["delivery_stage"] == "LEGACY_SENT_UNVERIFIED"
    assert classify_delivery_stage("DELIVERED")["delivery_stage"] == "DELIVERED"
    assert classify_delivery_stage("FAILED", "SMTP 550 Invalid recipient")["delivery_stage"] == "BOUNCED"
    assert classify_delivery_stage("FAILED", "ConnectTimeout while reaching smtp")["delivery_stage"] == "TIMEOUT"

    # 2. Daily report honesty when upstream market quotes experience total outage (0 quotes available)
    import decision.daily_report as dr_mod

    monkeypatch.setattr(dr_mod.gateway, "get_quote", lambda *a, **kw: {})
    monkeypatch.setattr(dr_mod.gateway, "get_market_overview", lambda *a, **kw: {})
    rep = generate_daily_report(universe=["NVDA", "0700.HK"], persist=False)
    headline_blob = f"{rep.get('headline', '')} {rep.get('summary', '')} {rep.get('markdown', '')} {rep}"
    assert "风平浪静" not in headline_blob
    assert rep.get("data_outage") is True or "异常" in headline_blob or "不可用" in headline_blob or "缺失" in headline_blob
