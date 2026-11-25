"""Tier 4 E2E Tests — Real-World End-to-End Application Scenarios (8 scenarios: T4-01..T4-08).

Derived strictly from `TEST_INFRA.md §7` and `PROJECT.md § Interface Contracts`.
Each scenario exercises an authentic multi-feature user workflow end-to-end
through FastAPI public HTTP endpoints against isolated temp SQLite + offline boundary fakes.
"""

from __future__ import annotations

import logging
import math
import warnings
from datetime import timedelta

import pytest
import redis

pytestmark = pytest.mark.tier4


def test_t4_01_us_equity_research_to_order_lifecycle(client, e2e_helpers):
    """T4-01: Full US equity research-to-order lifecycle (NVDA)."""
    # 1. Quote
    q_res = client.get("/api/market/quote/NVDA")
    assert q_res.status_code == 200
    quote = q_res.json()
    assert quote["canonical_symbol"] == "NVDA"
    assert quote["source"] == "yahoo_v8"
    assert quote["currency"] == "USD"
    assert quote["quality_status"] in {"REALTIME", "DELAYED", "EOD"}
    assert quote["price"] > 0

    # 2. Historical bars
    b_res = client.get("/api/market/bars/NVDA?period=1y")
    assert b_res.status_code == 200
    bars = b_res.json()
    assert isinstance(bars, list) and len(bars) >= 180
    assert [b["date"] for b in bars] == sorted(b["date"] for b in bars)

    # 3. 3D measured_v2 scoring
    s_res = client.get("/api/scoring/evaluate/NVDA")
    assert s_res.status_code == 200
    score = s_res.json()
    assert score["provenance"]["investment"]["method"] == "measured_v2"
    assert score["investment_score"] > 75.0
    assert e2e_helpers.extract_consensus(score) is not None
    assert e2e_helpers.extract_valuation_digestion(score) is not None

    # 4. Persisted score history
    h_res = client.get("/api/scoring/history/NVDA")
    assert h_res.status_code == 200
    hist = h_res.json()
    assert len(hist) >= 1
    assert hist[0]["composite_score"] == pytest.approx(score["composite_score"], abs=0.05)

    # 5. Evidence-grounded deterministic AI research brief
    r_res = client.get("/api/research/NVDA")
    assert r_res.status_code == 200
    research = r_res.json()
    assert research["generation_mode"] == "deterministic_evidence_brief"
    assert research["ai_interpretation"] is None
    assert len(research["evidences"]) >= 4
    assert len(research["ten_dimensions"]) == 10

    # 6. Generate trade plan
    p_res = client.post("/api/signals/generate-plan/NVDA?risk_budget_pct=1.5")
    assert p_res.status_code == 200
    plan = p_res.json()
    assert plan["status"] == "PENDING"
    assert plan["suggested_shares"] >= 1
    assert plan["stop_loss"] < plan["entry_price"] < plan["target_1"] < plan["target_2"]
    assert plan["risk_reward_ratio"] >= 2.0

    # 7. Confirm simulated order twice with identical idempotency key
    shares = int(plan["suggested_shares"])
    entry = float(plan["entry_price"])
    order_payload = {
        "symbol": "NVDA",
        "side": "BUY",
        "shares": shares,
        "price": entry,
        "idempotency_key": "t4-01-nvda-order-001",
    }
    o1 = client.post("/api/signals/confirm-order", json=order_payload)
    assert o1.status_code == 200
    o1_data = o1.json()
    assert o1_data["status"] == "FILLED"
    assert o1_data["duplicate"] is False
    assert o1_data["cash_after"] < o1_data["cash_before"]

    o2 = client.post("/api/signals/confirm-order", json=order_payload)
    assert o2.status_code == 200
    o2_data = o2.json()
    assert o2_data["duplicate"] is True
    assert o2_data["order_id"] == o1_data["order_id"]
    assert o2_data["cash_after"] == pytest.approx(o1_data["cash_after"], abs=0.01)

    # 8. Verify portfolio reflects exact holding & cash deduction
    pf_res = client.get("/api/signals/portfolio")
    assert pf_res.status_code == 200
    pf = pf_res.json()
    assert pf["account_available"] is True
    assert pf["cash"] == pytest.approx(o1_data["cash_after"], abs=0.05)
    nvda_hold = next((h for h in pf["holdings"] if h["symbol"] == "NVDA"), None)
    assert nvda_hold is not None
    assert nvda_hold["shares"] == shares
    assert any(o["order_id"] == o1_data["order_id"] for o in pf["recent_orders"])


def test_t4_02_multi_market_cross_border_portfolio_research(client):
    """T4-02: Multi-market cross-border portfolio research (US + HK + A-Share + BSE)."""
    batch_res = client.get("/api/market/quotes?symbols=NVDA,0700.HK,600519.SH,430047.BJ")
    assert batch_res.status_code == 200
    quotes = {q["canonical_symbol"]: q for q in batch_res.json()}
    assert set(quotes.keys()) == {"NVDA", "0700.HK", "600519.SH", "430047.BJ"}

    expected_meta = {
        "NVDA": ("us_equity", "USD", "America/New_York"),
        "0700.HK": ("hk_equity", "HKD", "Asia/Hong_Kong"),
        "600519.SH": ("a_share", "CNY", "Asia/Shanghai"),
        "430047.BJ": ("a_share", "CNY", "Asia/Shanghai"),
    }
    for sym, (mkt, ccy, tz) in expected_meta.items():
        q = quotes[sym]
        assert q["market"] == mkt
        assert q["currency"] == ccy
        assert q["market_timezone"] == tz
        assert q["price"] > 0

        sc = client.get(f"/api/scoring/evaluate/{sym}")
        assert sc.status_code == 200
        assert sc.json()["provenance"]["investment"]["method"] == "measured_v2"

        rs = client.get(f"/api/research/{sym}")
        assert rs.status_code == 200
        r_data = rs.json()
        assert r_data["canonical_symbol"] == sym
        assert r_data["currency"] == ccy
        assert r_data["market"] == mkt
        assert len(r_data["evidences"]) >= 4 and len(r_data["ten_dimensions"]) == 10

    status_res = client.get("/api/market/status")
    assert status_res.status_code == 200
    by_src = {r["source"]: r for r in status_res.json()}
    assert any(k == "yahoo_v8" and v["status"] == "HEALTHY" for k, v in by_src.items())
    assert any(k.startswith("tencent") and v["status"] == "HEALTHY" for k, v in by_src.items())


def test_t4_03_live_outage_to_warm_db_stale_to_recovery(client, provider_harness, e2e_helpers):
    """T4-03: Live provider cascade outage -> warm DB STALE continuity -> recovery."""
    # Phase 1: healthy providers warm DB quote, 260 daily bars, and fundamentals
    end_t_minus_2 = e2e_helpers.latest_weekday() - timedelta(days=4)
    base_bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=120.0, end_date=end_t_minus_2, seed=40301)
    provider_harness.register_symbol("NVDA", bars=base_bars, yf_info=e2e_helpers.make_strong_yf_info("NVDA", price=base_bars[-1]["close"]))

    assert client.get("/api/market/quote/NVDA").status_code == 200
    assert client.get("/api/market/bars/NVDA?period=2y").status_code == 200
    assert client.get("/api/scoring/evaluate/NVDA").status_code == 200

    # Phase 2: total live provider outage + cleared memory cache -> warm DB STALE continuity
    e2e_helpers.clear_runtime_caches()
    provider_harness.fail_provider("yahoo_v8", error=503)
    provider_harness.fail_provider("yfinance", error=RuntimeError("yf unreachable"))
    provider_harness.fail_provider("yfinance_info", error=RuntimeError("yf info unreachable"))
    provider_harness.fail_provider("tencent", error=TimeoutError("tencent timeout"))
    provider_harness.fail_provider("stooq", error=500)

    q_stale = client.get("/api/market/quote/NVDA?refresh=true")
    assert q_stale.status_code == 200
    assert q_stale.json()["quality_status"] == "STALE"
    assert q_stale.json()["price"] > 0

    b_stale = client.get("/api/market/bars/NVDA?period=3mo")
    assert b_stale.status_code == 200
    assert 45 <= len(b_stale.json()) <= 85

    s_stale = client.get("/api/scoring/evaluate/NVDA")
    assert s_stale.status_code == 200
    assert s_stale.json()["data_quality"]["quote_quality"] == "STALE"
    assert s_stale.json()["data_quality"]["score_status"] == "STALE_INPUT"

    r_stale = client.get("/api/research/NVDA?refresh=true")
    assert r_stale.status_code == 200
    assert len(r_stale.json()["ten_dimensions"]) == 10

    st_degraded = {r["source"]: r for r in client.get("/api/market/status").json()}
    assert st_degraded["yahoo_v8"]["status"] == "DEGRADED"
    assert st_degraded["yahoo_v8"]["error_count"] >= 1

    # Phase 3: cold unknown ticker GHOSTXYZ during outage -> 404/422, zero fabrication
    assert client.get("/api/market/quote/GHOSTXYZ").status_code == 404
    assert client.get("/api/market/bars/GHOSTXYZ").status_code == 404
    assert client.get("/api/scoring/evaluate/GHOSTXYZ").status_code == 422
    assert client.get("/api/research/GHOSTXYZ").status_code == 422

    # Phase 4: provider recovers with newer tail bars -> incremental merge & HEALTHY flip
    provider_harness.clear_failures()
    newer_bars = [dict(b) for b in base_bars]
    next_day = e2e_helpers.latest_weekday()
    if next_day.strftime("%Y-%m-%d") <= newer_bars[-1]["date"]:
        next_day = next_day + timedelta(days=3)
    recovery_close = 888.88
    newer_bars.append(
        {
            "date": next_day.strftime("%Y-%m-%d"),
            "open": 880.0,
            "high": 892.0,
            "low": 878.0,
            "close": recovery_close,
            "volume": 50_000_000.0,
        }
    )
    provider_harness.register_symbol("NVDA", bars=newer_bars, quote_price=recovery_close)
    e2e_helpers.clear_runtime_caches()

    b_rec = client.get("/api/market/bars/NVDA?period=2y")
    assert b_rec.status_code == 200
    assert b_rec.json()[-1]["close"] == pytest.approx(recovery_close, abs=0.05)

    q_rec = client.get("/api/market/quote/NVDA?refresh=true")
    assert q_rec.status_code == 200
    assert q_rec.json()["price"] == pytest.approx(recovery_close, abs=0.05)

    st_ok = {r["source"]: r for r in client.get("/api/market/status").json()}
    assert st_ok["yahoo_v8"]["status"] == "HEALTHY"


def test_t4_04_partial_financial_data_and_missing_vix_honesty(client, provider_harness, e2e_helpers):
    """T4-04: Partial financial data & missing VIX honesty across full stack."""
    provider_harness.set_vix(None)
    bars = e2e_helpers.generate_ohlcv_bars(count=180, start_price=110.0, seed=40401)
    provider_harness.register_symbol(
        "NVDA",
        bars=bars,
        pe_ratio=22.0,
        pb_ratio=None,
        market_cap=60_000_000_000.0,
        yf_info=e2e_helpers.make_partial_yf_info("NVDA", price=bars[-1]["close"], pe_ttm=22.0, roe=0.18),
    )

    # 1. Market overview VIX honesty
    ov = client.get("/api/market/overview").json()
    assert ov["vix_level"] is None
    assert ov["market_regime"] is None
    assert ov["vix_available"] is False

    # 2. Scoring honesty: measured_v2 + neutral 50.0 missing sub-factors + real 0.0 digestion
    sc = client.get("/api/scoring/evaluate/NVDA").json()
    assert sc["provenance"]["investment"]["method"] == "measured_v2"
    for missing_f in ("quality", "growth", "health", "cash_flow"):
        assert sc["breakdown"]["investment"][missing_f] == 50.0
    assert sc["breakdown"]["risk"]["systemic_risk"] == 50.0
    assert sc["breakdown"]["risk"]["event_risk"] == 50.0
    assert len(sc["provenance"]["investment"]["unavailable_inputs"]) >= 4
    assert any("vix" in s.lower() for s in sc["provenance"]["risk"]["unavailable_inputs"])
    assert any("earnings" in s.lower() or "财报" in s for s in sc["provenance"]["risk"]["unavailable_inputs"])
    dig = e2e_helpers.extract_valuation_digestion(sc)
    assert dig is not None and dig["digestion_years"] == 0.0

    # 3. Screener propagates measured_v2
    scr = client.post("/api/screener/scan", json={}).json()
    nvda_row = next(i for i in scr["items"] if i["symbol"] == "NVDA")
    assert nvda_row["score_method"] == "measured_v2"

    # 4. AI research handles partial metrics without formatting crashes
    rs = client.get("/api/research/NVDA")
    assert rs.status_code == 200
    assert "-数据暂缺" not in rs.text
    r_data = rs.json()
    assert len(r_data["ten_dimensions"]) == 10
    assert len(r_data["unavailable_metrics"]) >= 3


def test_t4_05_operator_config_tuning_restart_persistence_and_propagation(client, e2e_helpers):
    """T4-05: Operator live config tuning, restart persistence & full propagation."""
    from runtime_config import load_runtime_config

    # 1. Read initial persisted defaults
    init_cfg = client.get("/api/settings/config").json()
    assert init_cfg["persisted"] is True

    # 2. Baseline evaluation & active signals
    base_score = client.get("/api/scoring/evaluate/NVDA").json()
    client.post(
        "/api/settings/config",
        json={"decision_thresholds": {"l2_min_investment": 99.0, "l2_min_timing": 99.0}},
    )
    sig_before = client.get("/api/signals/active").json()
    assert "NVDA" not in {s["symbol"] for s in sig_before["l2_trade_opportunities"]}

    # 3. Reject unknown key & invalid weight sum without mutating config
    unk = client.post("/api/settings/config", json={"scoring_weights": {"bogus_key": 0.5}})
    assert unk.status_code == 200
    assert unk.json()["status"] == "NO_CHANGE"
    assert unk.json()["rejected_keys"]["scoring_weights"] == ["bogus_key"]

    bad = client.post("/api/settings/config", json={"scoring_weights": {"investment_weight": 0.0, "timing_weight": 0.0}})
    assert bad.status_code == 400

    # 4. Apply valid new weights & L2 thresholds
    upd = client.post(
        "/api/settings/config",
        json={
            "scoring_weights": {"investment_weight": 0.9, "timing_weight": 0.1, "risk_penalty": 0.0},
            "decision_thresholds": {
                "l2_min_investment": 50.0,
                "l2_min_timing": 40.0,
                "l2_max_risk": 90.0,
                "l1_max_risk_trigger": 95.0,
            },
        },
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "UPDATED"
    assert upd.json()["persisted"] is True

    # 5. Simulate process restart -> load_runtime_config reads DB
    reloaded_cfg, persisted = load_runtime_config()
    assert persisted is True
    assert reloaded_cfg["scoring_weights"]["investment_weight"] == 0.9
    assert reloaded_cfg["decision_thresholds"]["l2_min_investment"] == 50.0

    # 6. Verify full propagation across evaluate, active signals, screener, and daily brief
    # (SC-6: must take immediate effect without manual cache clearing)
    new_score = client.get("/api/scoring/evaluate/NVDA").json()
    expected = e2e_helpers.compute_expected_composite(
        new_score["investment_score"], new_score["timing_score"], new_score["risk_score"], 0.9, 0.1, 0.0
    )
    assert new_score["composite_score"] == pytest.approx(expected, abs=0.11)
    assert new_score["composite_score"] != base_score["composite_score"]

    sig_after = client.get("/api/signals/active").json()
    assert "NVDA" in {s["symbol"] for s in sig_after["l2_trade_opportunities"]}

    scr_after = client.post("/api/screener/scan", json={}).json()
    nvda_scr = next(i for i in scr_after["items"] if i["symbol"] == "NVDA")
    assert nvda_scr["score_method"] == "measured_v2"
    assert nvda_scr["composite_score"] == pytest.approx(new_score["composite_score"], abs=0.15)

    brief = client.get("/api/signals/daily-brief?force_regenerate=true").json()
    assert brief["status"] == "GENERATED"
    assert brief["l2_count"] >= 1
    assert "heuristic_v1" not in (brief.get("data_note") or "")


def test_t4_06_dual_mode_cache_lifecycle_redis_healthy_to_outage(
    client, monkeypatch, provider_harness, fake_redis_state, e2e_helpers
):
    """T4-06: Dual-mode cache lifecycle (Redis healthy -> outage fallback -> honest health)."""
    # 1. Boot with USE_REDIS=True and healthy FakeRedis
    e2e_helpers.reconfigure_gateway_cache(monkeypatch, use_redis=True, redis_url="redis://localhost:6379/0")
    h1 = client.get("/api/settings/health").json()
    assert h1["redis_configured"] is True
    assert h1["redis_connected"] is True
    assert h1["redis_error"] is None
    assert "Redis" in h1["cache_type"]

    # 2. Fetch quote twice: first populates Redis, second is cache hit with zero extra upstream call
    provider_harness.reset_call_log()
    q1 = client.get("/api/market/quote/NVDA")
    assert q1.status_code == 200
    calls_1 = provider_harness.count_calls(symbol="NVDA")
    assert calls_1 >= 1
    assert fake_redis_state.set_count >= 1

    q2 = client.get("/api/market/quote/NVDA")
    assert q2.status_code == 200
    assert q2.json()["cache_hit"] is True
    assert provider_harness.count_calls(symbol="NVDA") == calls_1

    # 3. Inject Redis outage -> subsequent requests degrade seamlessly to memory LRU
    fake_redis_state.set_error(redis.exceptions.ConnectionError("redis connection dropped"))
    qa = client.get("/api/market/quote/AAPL")
    ba = client.get("/api/market/bars/AAPL?period=3mo")
    assert qa.status_code == 200 and qa.json()["price"] > 0
    assert ba.status_code == 200 and len(ba.json()) >= 45

    # 4. Health probe truthfully switches to disconnected + in-memory fallback
    h2 = client.get("/api/settings/health").json()
    assert h2["redis_configured"] is True
    assert h2["redis_connected"] is False
    assert h2["redis_error"] is not None
    assert "进程内缓存" in h2["cache_type"]


def test_t4_07_ai_research_operational_matrix_and_secret_isolation(
    client, monkeypatch, provider_harness, e2e_helpers, caplog
):
    """T4-07: AI Research operational matrix (no-key -> LLM synthesis -> error fallback + secret isolation)."""
    caplog.set_level(logging.DEBUG)

    # 1. No API key -> deterministic evidence brief
    r1 = client.get("/api/research/NVDA")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["llm_configured"] is False
    assert d1["generation_mode"] == "deterministic_evidence_brief"
    assert d1["llm_status"] == "not_configured"
    assert d1["ai_interpretation"] is None
    assert len(d1["evidences"]) >= 4
    assert len(d1["ten_dimensions"]) == 10
    assert len(d1["falsification_conditions"]) >= 1

    # 2. Canary secret key + mocked 200 LLM synthesis
    canary = "sk-t407-secret-canary-4455667788"
    e2e_helpers.configure_llm_env(monkeypatch, api_key=canary)
    provider_harness.reset_call_log()
    provider_harness.llm_mode = "ok"
    provider_harness.llm_response_text = "依据 [E1] 和 [E2] 的实测数据，综合盈利表现稳健，但应关注 [E4] 证伪条件。"

    r2 = client.get("/api/research/NVDA?refresh=true")
    assert r2.status_code == 200
    assert canary not in r2.text
    d2 = r2.json()
    assert d2["llm_configured"] is True
    assert d2["generation_mode"] == "llm_synthesized"
    assert d2["llm_status"] == "ok"
    assert d2["llm_error"] is None
    assert isinstance(d2["ai_interpretation"], dict)
    assert d2["ai_interpretation"]["type"] == "ai_interpretation"
    assert "[E1]" in d2["ai_interpretation"]["content"]
    assert len(d2["facts"]) >= 1
    assert all(f["type"] == "fact" for f in d2["facts"])

    # 3. LLM 500 echoing auth header -> HTTP 200 graceful fallback + zero secret leakage everywhere (including logs)
    provider_harness.llm_mode = "http_500_echo_secret"
    r3 = client.get("/api/research/NVDA?refresh=true")
    assert r3.status_code == 200
    assert canary not in r3.text
    d3 = r3.json()
    assert d3["generation_mode"] == "deterministic_evidence_brief"
    assert d3["llm_status"] == "error_fallback"
    assert d3["ai_interpretation"] is None
    assert isinstance(d3["llm_error"], str) and d3["llm_error"].strip()

    assert len(provider_harness.llm_calls) >= 2
    assert canary not in caplog.text
    assert canary not in client.get("/api/settings/health").text
    assert canary not in client.get("/api/settings/config").text


def test_t4_08_backtest_discipline_benchmark_honesty_hygiene(client, provider_harness, e2e_helpers):
    """T4-08: Quantitative backtest discipline, benchmark honesty & repo hygiene."""
    # 1. Registered strategies >= 3
    strats = client.get("/api/backtest/strategies")
    assert strats.status_code == 200
    assert len(strats.json()) >= 3

    # 2. Valid 2y run with real SPY benchmark -> INDEX_BARS, available=True, zero Pandas4Warning
    with warnings.catch_warnings(record=True) as w_ok:
        warnings.simplefilter("always")
        bt_ok = client.post(
            "/api/backtest/run",
            json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "2y", "initial_capital": 100000.0},
        )
    assert bt_ok.status_code == 200
    ok_data = bt_ok.json()
    assert ok_data["success"] is True
    assert ok_data["benchmark"]["source"] == "INDEX_BARS"
    assert ok_data["benchmark"]["available"] is True
    assert ok_data["benchmark"]["symbol"] == "SPY"
    assert math.isfinite(ok_data["metrics"]["total_return_pct"])
    assert not [w for w in w_ok if "pandas4" in w.category.__name__.lower()]

    # 3. Unavailable benchmark -> BUY_AND_HOLD_SELF, available=False, benchmark_error set
    provider_harness.fail_all_live_providers(symbol="SPY", error=503)
    e2e_helpers.clear_runtime_caches()
    # Remove any persisted SPY bars so benchmark genuinely fails
    from database import SessionLocal
    from models.market import HistoricalBar

    db = SessionLocal()
    try:
        db.query(HistoricalBar).filter(HistoricalBar.symbol == "SPY").delete()
        db.commit()
    finally:
        db.close()

    with warnings.catch_warnings(record=True) as w_fb:
        warnings.simplefilter("always")
        bt_fb = client.post(
            "/api/backtest/run",
            json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "2y", "initial_capital": 100000.0},
        )
    assert bt_fb.status_code == 200
    fb_data = bt_fb.json()
    assert fb_data["benchmark"]["source"] == "BUY_AND_HOLD_SELF"
    assert fb_data["benchmark"]["available"] is False
    assert fb_data["benchmark_error"]
    assert not [w for w in w_fb if "pandas4" in w.category.__name__.lower()]

    # 4. Insufficient history fails data gate cleanly (HTTP 422 GATE_FAILED)
    provider_harness.register_symbol("TINYBT", bars=e2e_helpers.generate_ohlcv_bars(count=10, seed=40801))
    bt_gate = client.post(
        "/api/backtest/run",
        json={"symbol": "TINYBT", "strategy_id": "ma_trend_cross", "period": "1y"},
    )
    assert bt_gate.status_code == 422
    assert bt_gate.json()["detail"]["code"] == "GATE_FAILED"

    # 5. Legacy cleanup artifacts absent
    assert not (e2e_helpers.BACKEND_DIR / "app").exists()
    assert not (e2e_helpers.BACKEND_DIR / "adapters" / "engine_bridges.py").exists()
