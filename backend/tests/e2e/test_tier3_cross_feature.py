"""Tier 3 E2E Tests — Cross-Feature Pairwise Combinations (20 tests: T3-01..T3-20).

Derived strictly from `TEST_INFRA.md §6` and `PROJECT.md § Interface Contracts`.
Tests genuine pairwise interactions across F3..F17 without mocking internal logic.
"""

from __future__ import annotations

import json
import math
import re

import pytest
import redis

pytestmark = pytest.mark.tier3


def test_t3_01_f3_x_f4_cross_market_fallback_chains(client, provider_harness):
    # HK falls back from Yahoo v8 -> Tencent; A-Share & BSE prefer Tencent directly
    provider_harness.fail_provider("yahoo_v8", error=500, symbol="0700.HK")

    cases = [
        ("700.hk", "0700.HK", "hk_equity", "HKD", "Asia/Hong_Kong"),
        ("600519", "600519.SH", "a_share", "CNY", "Asia/Shanghai"),
        ("430047.BJ", "430047.BJ", "a_share", "CNY", "Asia/Shanghai"),
    ]
    for raw_sym, canonical, market, currency, tz in cases:
        res = client.get(f"/api/market/quote/{raw_sym}")
        assert res.status_code == 200, f"{raw_sym} failed: {res.text}"
        q = res.json()
        assert q["canonical_symbol"] == canonical
        assert q["market"] == market
        assert q["currency"] == currency
        assert q["market_timezone"] == tz
        assert q["source"].startswith("tencent")
        assert q["price"] > 0


def test_t3_02_f4_x_f5_secondary_fallback_persists_then_stale_sliced(client, provider_harness, e2e_helpers):
    from data_gateway.gateway import gateway

    bars_300 = e2e_helpers.generate_ohlcv_bars(count=300, start_price=120.0, seed=3021)
    provider_harness.register_symbol("F4F5", bars=bars_300)
    provider_harness.fail_provider("yahoo_v8", error=503, symbol="F4F5")
    provider_harness.fail_provider("yfinance", error=RuntimeError("yf down"), symbol="F4F5")

    # Fetch via secondary provider (tencent) -> persists to historical_bars
    bars_live, prov_live = gateway.get_bars_with_provenance("F4F5", period="2y", force_refresh=True)
    assert len(bars_live) == 300
    assert prov_live["source"].startswith("tencent")

    # Total live outage + cleared memory cache -> serves persisted DB bars as STALE sliced to 3mo
    e2e_helpers.clear_runtime_caches()
    provider_harness.fail_all_live_providers(symbol="F4F5", error=503)

    bars_stale, prov_stale = gateway.get_bars_with_provenance("F4F5", period="3mo", force_refresh=True)
    assert prov_stale["quality_status"] == "STALE"
    assert 45 <= len(bars_stale) <= 85

    http_res = client.get("/api/market/bars/F4F5?period=3mo")
    assert http_res.status_code == 200
    assert 45 <= len(http_res.json()) <= 85


def test_t3_03_f4_x_f8_fallback_cascade_populates_market_status(client, provider_harness):
    provider_harness.fail_provider("yahoo_v8", error=500, symbol="NVDA")
    provider_harness.fail_provider("yfinance", error=RuntimeError("yf error"), symbol="NVDA")

    res = client.get("/api/market/quote/NVDA?refresh=true")
    assert res.status_code == 200
    assert res.json()["source"].startswith("tencent")

    status_res = client.get("/api/market/status")
    assert status_res.status_code == 200
    by_src = {r["source"]: r for r in status_res.json()}
    assert by_src["yahoo_v8"]["status"] == "DEGRADED"
    assert by_src["yahoo_v8"]["error_count"] >= 1
    assert by_src["yfinance"]["status"] == "DEGRADED"
    assert by_src["yfinance"]["error_count"] >= 1
    assert any(k.startswith("tencent") and v["status"] == "HEALTHY" for k, v in by_src.items())


def test_t3_04_f5_x_f10_incremental_breakout_merge_updates_timing(client, provider_harness, e2e_helpers):
    # Phase 1: 245-bar downtrend persisted in DB
    base_260 = e2e_helpers.generate_ohlcv_bars(count=260, start_price=150.0, daily_return=-0.002, volatility=0.008, seed=3041)
    prefix_245 = [dict(b) for b in base_260[:245]]
    provider_harness.register_symbol("BRKO", bars=prefix_245)

    r_before = client.get("/api/scoring/evaluate/BRKO")
    assert r_before.status_code == 200
    timing_before = r_before.json()["timing_score"]

    # Phase 2: append 15 strong breakout bars with heavy volume
    merged_260 = [dict(b) for b in prefix_245]
    p = merged_260[-1]["close"]
    for b_orig in base_260[245:]:
        p = round(p * 1.022, 4)
        merged_260.append(
            {
                "date": b_orig["date"],
                "open": round(p * 0.992, 4),
                "high": round(p * 1.01, 4),
                "low": round(p * 0.988, 4),
                "close": p,
                "volume": 65_000_000.0,
            }
        )
    provider_harness.register_symbol("BRKO", bars=merged_260)
    e2e_helpers.clear_runtime_caches()

    r_after = client.get("/api/scoring/evaluate/BRKO")
    assert r_after.status_code == 200
    timing_after = r_after.json()["timing_score"]
    assert timing_after > timing_before + 10.0


def test_t3_05_f6_x_f4_cache_hit_and_refresh_bypass_both_modes(client, monkeypatch, provider_harness, fake_redis_state, e2e_helpers):
    for use_redis in (False, True):
        fake_redis_state.reset()
        e2e_helpers.reconfigure_gateway_cache(monkeypatch, use_redis=use_redis)
        provider_harness.reset_call_log()

        q1 = client.get("/api/market/quote/NVDA")
        assert q1.status_code == 200
        calls_after_1 = provider_harness.count_calls(symbol="NVDA")
        assert calls_after_1 >= 1

        q2 = client.get("/api/market/quote/NVDA")
        assert q2.status_code == 200
        assert q2.json()["cache_hit"] is True
        assert provider_harness.count_calls(symbol="NVDA") == calls_after_1

        # ?refresh=true bypasses cache and pulls updated price
        new_price = 199.95 if not use_redis else 205.55
        provider_harness.profiles["NVDA"].quote_price = new_price
        q3 = client.get("/api/market/quote/NVDA?refresh=true")
        assert q3.status_code == 200
        assert provider_harness.count_calls(symbol="NVDA") > calls_after_1
        assert q3.json()["price"] == pytest.approx(new_price, abs=0.1)


def test_t3_06_f6_x_f8_redis_outage_degrades_lru_keeps_provider_healthy(client, monkeypatch, fake_redis_state, e2e_helpers):
    fake_redis_state.set_error(redis.exceptions.ConnectionError("redis connection refused"))
    e2e_helpers.reconfigure_gateway_cache(monkeypatch, use_redis=True, redis_url="redis://localhost:6379/0")

    q = client.get("/api/market/quote/NVDA")
    assert q.status_code == 200
    assert q.json()["price"] > 0

    st = client.get("/api/market/status").json()
    assert any(r["status"] == "HEALTHY" for r in st)

    health = client.get("/api/settings/health").json()
    assert health["redis_configured"] is True
    assert health["redis_connected"] is False
    assert health["redis_error"] is not None
    assert "进程内缓存" in health["cache_type"]


def test_t3_07_f7_x_f11_yfinance_plus_tencent_supplement_drives_measured_v2(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=180, start_price=100.0, seed=3071)
    # yfinance has strong quality/ROE/growth/FCF, omits trailingPE -> Tencent supplies PE=18.0
    yf_no_pe = e2e_helpers.make_strong_yf_info("HYBR", price=bars[-1]["close"])
    yf_no_pe.pop("trailingPE", None)
    yf_no_pe.pop("pegRatio", None)

    provider_harness.register_symbol(
        "HYBR",
        bars=bars,
        pe_ratio=18.0,
        pb_ratio=4.5,
        market_cap=400_000_000_000.0,
        yf_info=yf_no_pe,
    )

    res = client.get("/api/scoring/evaluate/HYBR")
    assert res.status_code == 200
    data = res.json()
    prov = data["provenance"]["investment"]
    assert prov["method"] == "measured_v2"
    assert prov["measured_inputs"]["pe_ttm"] == pytest.approx(18.0, abs=0.1)
    assert prov["measured_inputs"]["roe"] == pytest.approx(0.90, abs=0.01)
    assert data["investment_score"] > 75.0


def test_t3_08_f7_x_f12b_fundamentals_feed_digestion_and_consensus(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=180, start_price=120.0, daily_return=0.0015, seed=3081)
    info = e2e_helpers.make_strong_yf_info("DIGC", price=bars[-1]["close"])
    info["trailingPE"] = 50.0
    info["earningsGrowth"] = 0.25
    info["revenueGrowth"] = 0.25
    info.pop("pegRatio", None)
    provider_harness.register_symbol("DIGC", bars=bars, pe_ratio=50.0, yf_info=info)

    res = client.get("/api/scoring/evaluate/DIGC")
    assert res.status_code == 200
    data = res.json()

    dig = e2e_helpers.extract_valuation_digestion(data)
    assert dig is not None
    assert dig["digestion_years"] == pytest.approx(3.11, abs=0.05)
    assert dig["peg"] == pytest.approx(2.0, abs=0.05)

    cons = e2e_helpers.extract_consensus(data)
    assert cons is not None
    assert -5.0 <= cons["investment_modifier"] <= 5.0
    assert isinstance(cons["school_votes"], list) and len(cons["school_votes"]) >= 3


def test_t3_09_f7_x_f12a_earnings_days_and_beta_flow_to_risk_scorer(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=180, start_price=100.0, volatility=0.012, seed=3091)
    imminent_info = e2e_helpers.make_strong_yf_info("EARN2", price=bars[-1]["close"], next_earnings_days=2)
    imminent_info["beta"] = 1.8
    missing_info = e2e_helpers.make_strong_yf_info("EARNN", price=bars[-1]["close"], next_earnings_days=None)
    missing_info["beta"] = 1.0

    provider_harness.register_symbol("EARN2", bars=bars, yf_info=imminent_info)
    provider_harness.register_symbol("EARNN", bars=bars, yf_info=missing_info)

    r_imm = client.get("/api/scoring/evaluate/EARN2").json()
    r_mis = client.get("/api/scoring/evaluate/EARNN").json()

    assert r_imm["breakdown"]["risk"]["event_risk"] >= 75.0
    assert r_mis["breakdown"]["risk"]["event_risk"] == 50.0
    assert r_imm["risk_score"] > r_mis["risk_score"]
    assert any("earnings" in s.lower() or "财报" in s for s in r_mis["provenance"]["risk"]["unavailable_inputs"])


def test_t3_10_f9_x_f12b_standalone_adapters_compute_bounded_consensus_and_digestion(client, monkeypatch, tmp_path, e2e_helpers):
    from config import settings

    monkeypatch.setattr(settings, "ADAPTERS_VR_PATH", str(tmp_path / "no_vr"))
    monkeypatch.setattr(settings, "ADAPTERS_VT_PATH", str(tmp_path / "no_vt"))
    monkeypatch.setattr(settings, "ADAPTERS_UZI_PATH", str(tmp_path / "no_uzi"))

    ad = client.get("/api/settings/adapters").json()["adapters"]
    assert set(ad.keys()) == {"vibe_research", "vibe_trading", "uzi_skill"}
    assert all(v["status"] == "STANDALONE_FALLBACK" for v in ad.values())

    sc = client.get("/api/scoring/evaluate/NVDA").json()
    cons = e2e_helpers.extract_consensus(sc)
    dig = e2e_helpers.extract_valuation_digestion(sc)
    assert cons is not None and -5.0 <= cons["investment_modifier"] <= 5.0 and -3.0 <= cons["timing_modifier"] <= 3.0
    assert dig is not None and "digestion_years" in dig


def test_t3_11_f10_x_f12a_benchmark_and_stock_bars_with_null_vix(client, provider_harness, e2e_helpers):
    provider_harness.set_vix(None)
    stock_bars = e2e_helpers.generate_ohlcv_bars(
        count=260, start_price=100.0, daily_return=0.002, volatility=0.006, breakout_tail=True, seed=3111
    )
    bench_bars = e2e_helpers.generate_ohlcv_bars(
        count=260, start_price=500.0, daily_return=-0.001, volatility=0.004, seed=3112
    )
    provider_harness.register_symbol("VIXN", bars=stock_bars)
    provider_harness.register_symbol("SPY", bars=bench_bars)

    data = client.get("/api/scoring/evaluate/VIXN").json()
    assert data["data_quality"]["vix_available"] is False
    assert data["data_quality"]["vix_level"] is None
    assert data["breakdown"]["risk"]["systemic_risk"] == 50.0
    assert math.isfinite(data["timing_score"]) and data["timing_score"] > 50.0
    assert math.isfinite(data["breakdown"]["risk"]["volatility"])
    assert math.isfinite(data["breakdown"]["risk"]["max_drawdown"])


def test_t3_12_f11_x_f12b_partial_fundamentals_neutral_real_zero_digestion_unavailable_uzi(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=180, start_price=90.0, seed=3121)
    info = {
        "symbol": "PARTZ",
        "shortName": "OnlyPE Corp",
        "regularMarketPrice": bars[-1]["close"],
        "trailingPE": 20.0,
    }
    provider_harness.register_symbol("PARTZ", bars=bars, pe_ratio=20.0, pb_ratio=None, market_cap=None, yf_info=info)

    res = client.get("/api/scoring/evaluate/PARTZ")
    assert res.status_code == 200
    data = res.json()

    inv_bd = data["breakdown"]["investment"]
    for missing_f in ("quality", "profitability", "growth", "health", "cash_flow"):
        assert inv_bd[missing_f] == 50.0

    dig = e2e_helpers.extract_valuation_digestion(data)
    assert dig is not None
    assert dig["digestion_years"] == 0.0  # real zero since 0 < 20.0 <= 25.0

    cons = e2e_helpers.extract_consensus(data)
    assert cons is not None
    assert any(v.get("status") == "unavailable" for v in cons["school_votes"])


def test_t3_13_f13_x_f11_config_weights_shift_evaluate_composite(client, e2e_helpers):
    base = client.get("/api/scoring/evaluate/NVDA").json()
    upd = client.post(
        "/api/settings/config",
        json={"scoring_weights": {"investment_weight": 0.9, "timing_weight": 0.1, "risk_penalty": 0.0}},
    )
    assert upd.status_code == 200

    # SC-6: config update must take immediate effect without manual cache clearing
    after = client.get("/api/scoring/evaluate/NVDA").json()
    expected = e2e_helpers.compute_expected_composite(
        after["investment_score"], after["timing_score"], after["risk_score"], 0.9, 0.1, 0.0
    )
    assert after["composite_score"] == pytest.approx(expected, abs=0.11)
    assert after["composite_score"] != base["composite_score"]
    assert after["calculation_trace"]["composite_weights"]["investment_weight"] == pytest.approx(0.9, abs=0.01)
    assert after["calculation_trace"]["composite_weights"]["risk_penalty"] == 0.0


def test_t3_14_f13_x_f12a_config_thresholds_reclassify_active_signals(client):
    # Strict threshold -> NVDA cannot trigger L2, falls into L3 watchlist
    client.post(
        "/api/settings/config",
        json={"decision_thresholds": {"l2_min_investment": 99.0, "l2_min_timing": 99.0, "l1_max_risk_trigger": 95.0}},
    )
    strict = client.get("/api/signals/active").json()
    strict_l2_syms = {s["symbol"] for s in strict["l2_trade_opportunities"]}
    strict_l3_syms = {s["symbol"] for s in strict["l3_watchlist"]}
    assert "NVDA" not in strict_l2_syms
    assert "NVDA" in strict_l3_syms

    # Relaxed threshold -> NVDA immediately moves to L2 REVIEW_CANDIDATE
    client.post(
        "/api/settings/config",
        json={
            "decision_thresholds": {
                "l2_min_investment": 50.0,
                "l2_min_timing": 40.0,
                "l2_max_risk": 90.0,
                "l1_max_risk_trigger": 95.0,
            }
        },
    )
    relaxed = client.get("/api/signals/active").json()
    l2_nvda = [s for s in relaxed["l2_trade_opportunities"] if s["symbol"] == "NVDA"]
    assert len(l2_nvda) == 1
    assert l2_nvda[0]["decision"]["level"] == "L2"
    assert l2_nvda[0]["decision"]["type"] == "REVIEW_CANDIDATE"


def test_t3_15_f13_x_f17_screener_and_daily_brief_propagate_measured_v2_and_config(client, e2e_helpers):
    client.post(
        "/api/settings/config",
        json={"scoring_weights": {"investment_weight": 0.85, "timing_weight": 0.15, "risk_penalty": 0.0}},
    )

    scr = client.post("/api/screener/scan", json={}).json()
    assert scr["status"] == "OK"
    assert scr["matches_count"] >= 1
    nvda_item = next(i for i in scr["items"] if i["symbol"] == "NVDA")
    assert nvda_item["score_method"] == "measured_v2"
    expected_comp = e2e_helpers.compute_expected_composite(
        nvda_item["investment_score"], nvda_item["timing_score"], nvda_item["risk_score"], 0.85, 0.15, 0.0
    )
    assert nvda_item["composite_score"] == pytest.approx(expected_comp, abs=0.15)
    assert "heuristic_v1" not in (scr.get("score_note") or "")

    brief = client.get("/api/signals/daily-brief?force_regenerate=true").json()
    assert brief["status"] == "GENERATED"
    assert "heuristic_v1" not in (brief.get("data_note") or "")
    assert isinstance(brief["markdown"], str) and "# " in brief["markdown"]


def test_t3_16_f14_x_f3_cross_market_normalized_symbols_in_research(client):
    cases = [
        ("700.hk", "0700.HK", "hk_equity", "HKD", "Asia/Hong_Kong"),
        ("600519", "600519.SH", "a_share", "CNY", "Asia/Shanghai"),
        ("brk.b", "BRK.B", "us_equity", "USD", "America/New_York"),
    ]
    for raw_sym, canonical, market, currency, tz in cases:
        res = client.get(f"/api/research/{raw_sym}")
        assert res.status_code == 200, f"Research failed for {raw_sym}: {res.text}"
        data = res.json()
        assert data["canonical_symbol"] == canonical
        assert data["market"] == market
        assert data["currency"] == currency
        assert data["market_timezone"] == tz
        assert len(data["evidences"]) >= 4
        assert len(data["ten_dimensions"]) == 10


def test_t3_17_f14_x_f7_partial_fundamentals_propagate_into_research(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=180, start_price=100.0, seed=3171)
    provider_harness.register_symbol(
        "PARTF",
        bars=bars,
        pe_ratio=22.0,
        pb_ratio=None,
        yf_info=e2e_helpers.make_partial_yf_info("PARTF", price=bars[-1]["close"], pe_ttm=22.0, roe=0.18),
    )

    res = client.get("/api/research/PARTF")
    assert res.status_code == 200
    assert "-数据暂缺" not in res.text
    data = res.json()
    assert isinstance(data["unavailable_metrics"], list) and len(data["unavailable_metrics"]) >= 3
    assert len(data["evidences"]) >= 4
    assert len(data["ten_dimensions"]) == 10
    valid_ids = {e["id"] for e in data["evidences"]}
    for d in data["ten_dimensions"]:
        assert set(d["evidence_refs"]).issubset(valid_ids)


def test_t3_18_f14_x_f11_single_pass_measured_v2_evaluation_in_research(client, provider_harness, e2e_helpers):
    e2e_helpers.clear_runtime_caches()
    provider_harness.reset_call_log()

    res = client.get("/api/research/NVDA")
    assert res.status_code == 200
    data = res.json()

    # Single-pass evaluation (AI-5): must invoke live upstream at least once without redundant fetches
    assert len(provider_harness.call_log) >= 1
    assert provider_harness.count_calls(provider="yfinance_info", symbol="NVDA") <= 1
    assert provider_harness.count_calls(provider="yahoo_v8", symbol="NVDA") <= 2

    # Research payload must embed actual measured_v2 provenance & scores matching /api/scoring/evaluate/NVDA
    full_text = str(data["evidences"]) + " " + str(data["inferences"]) + " " + str(data["provenance"])
    assert "measured_v2" in full_text or (data.get("provenance") or {}).get("investment", {}).get("method") == "measured_v2"
    assert len(data["inferences"]) >= 1

    ev_res = client.get("/api/scoring/evaluate/NVDA")
    assert ev_res.status_code == 200
    ev = ev_res.json()
    research_blob = json.dumps(
        {
            "evidences": data["evidences"],
            "inferences": data["inferences"],
            "ten_dimensions": data["ten_dimensions"],
        },
        ensure_ascii=False,
    )
    embedded_nums = [float(x) for x in re.findall(r"\b\d+(?:\.\d+)?\b", research_blob)]
    for dim_key in ("investment_score", "timing_score", "risk_score"):
        target = float(ev[dim_key])
        assert any(abs(n - target) <= 0.5 for n in embedded_nums), (
            f"Research report missing evaluated {dim_key}={target}; embedded numbers did not match"
        )


def test_t3_18b_research_scores_equal_the_canonical_rating_api(client, provider_harness, e2e_helpers):
    """同一标的、同一时刻：研究页与评级接口必须是同一个数（Phase-1 单一真源）。

    Regression: /api/research passed prefetched bars (including today's forming bar)
    into the fusion engine, while /api/scoring/evaluate dropped unclosed bars, so the
    same symbol showed timing 85.8 on one page and 84.7 on another.
    """
    e2e_helpers.clear_runtime_caches()
    research = client.get("/api/research/NVDA").json()
    ev = client.get("/api/scoring/evaluate/NVDA").json()
    for key in ("investment_score", "timing_score", "risk_score", "composite_score"):
        assert research["scores"][key] == ev[key], (
            key,
            research["scores"][key],
            ev[key],
        )
    assert ev["data_quality"]["bar_window"] == "closed_only"
    assert ev["data_quality"]["unclosed_bars_dropped"] >= 0
    assert ev["score_kind"] == "rating"

    # 研究立场必须与策略账本对照，并把结论写进第 9 维（不能研报说多、信号说空却无人提示）。
    consistency = research["signal_consistency"]
    assert consistency["status"] in {
        "NO_FORMAL_SIGNAL",
        "ALIGNED",
        "CONFLICT",
        "RESEARCH_NEUTRAL",
        "UNKNOWN_DIRECTION",
        "LEDGER_UNAVAILABLE",
    }
    assert consistency["research_stance"] in {"BULLISH", "NEUTRAL", "BEARISH"}
    decision = research["scores"]["decision"]
    expected_stance = (
        "BEARISH"
        if decision["level"] == "L1"
        or research["scores"]["risk_score"] >= float(decision["thresholds"]["l1_max_risk_trigger"])
        else (
            "BULLISH"
            if decision["level"] == "L2"
            or (
                research["scores"]["investment_score"] >= float(decision["thresholds"]["l2_min_investment"])
                and research["scores"]["timing_score"] >= float(decision["thresholds"]["l2_min_timing"])
                and research["scores"]["risk_score"] <= float(decision["thresholds"]["l2_max_risk"])
            )
            else "NEUTRAL"
        )
    )
    assert consistency["research_stance"] == expected_stance
    matrix_dim = next(d for d in research["ten_dimensions"] if d["index"] == 9)
    assert "策略账本对照" in matrix_dim["content"]

    # 6D research view must not claim to be the rating.
    qa = client.get("/api/engine/quant-analysis/NVDA")
    if qa.status_code == 200:
        body = qa.json()
        assert body.get("score_kind") == "research_only"
        assert body.get("deprecated_for_rating") is True


def test_t3_18c_screener_scores_equal_the_rating_api(client, provider_harness, e2e_helpers):
    """选股雷达与评级接口对同一标的必须给出同一组分数（跨页一致性）。"""
    e2e_helpers.clear_runtime_caches()
    scan = client.post("/api/screener/scan", json={"custom_symbols": ["NVDA"]})
    assert scan.status_code == 200, scan.text
    body = scan.json()
    rows = body.get("items") or body.get("results") or []
    assert rows, body
    row = next(item for item in rows if str(item.get("symbol", "")).upper() == "NVDA")

    ev = client.get("/api/scoring/evaluate/NVDA").json()
    for key in ("investment_score", "timing_score", "risk_score", "composite_score"):
        assert float(row[key]) == pytest.approx(float(ev[key]), abs=1e-6), (
            key,
            row.get(key),
            ev.get(key),
        )


def test_t3_18d_threaded_screener_matches_sequential(client, provider_harness, e2e_helpers, monkeypatch):
    """并发评估与串行评估必须给出同一组分数（本地 SQLite 也允许并发）。"""
    symbols = ["NVDA", "AAPL", "MSFT"]
    e2e_helpers.clear_runtime_caches()
    seq = client.post("/api/screener/scan", json={"custom_symbols": symbols}).json()
    seq_map = {item["symbol"]: item for item in (seq.get("items") or seq.get("results") or [])}
    assert seq_map, seq

    # 去掉 pytest 标记，让扫描走线程池（本地 SQLite 路径）
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    e2e_helpers.clear_runtime_caches()
    par = client.post("/api/screener/scan", json={"custom_symbols": symbols}).json()
    par_map = {item["symbol"]: item for item in (par.get("items") or par.get("results") or [])}
    assert par_map, par

    assert set(seq_map) == set(par_map)
    for symbol, expected in seq_map.items():
        for key in ("investment_score", "timing_score", "risk_score", "composite_score"):
            assert float(par_map[symbol][key]) == pytest.approx(float(expected[key]), abs=1e-6), (symbol, key)


def test_t3_18e_signals_portfolio_and_trading_overview_agree(client, provider_harness, e2e_helpers):
    """同一笔持仓，信号页与交易页必须给出同一组现金/市值/总资产。"""
    from database import SessionLocal
    from models.trade import PortfolioHolding, SimulatedAccount
    from models.trading import AccountSnapshot

    e2e_helpers.clear_runtime_caches()
    db = SessionLocal()
    try:
        # 自包含：固定现金、清掉旧快照，避免受其他用例的执行顺序影响
        account = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
        if account is None:
            account = SimulatedAccount(base_currency="USD", starting_cash=200000.0, cash=200000.0)
            db.add(account)
        account.base_currency = "USD"
        account.cash = 200000.0
        account.starting_cash = 200000.0
        db.query(AccountSnapshot).delete()
        db.query(PortfolioHolding).filter_by(symbol="NVDA").delete()
        db.add(
            PortfolioHolding(
                symbol="NVDA",
                currency="USD",
                quantity=10.0,
                avg_cost=100.0,
                current_price=100.0,
                market_value=1000.0,
                unrealized_pnl=0.0,
                pnl_percent=0.0,
            )
        )
        db.commit()
    finally:
        db.close()

    try:
        sig = client.get("/api/signals/portfolio", params={"base_currency": "USD"})
        assert sig.status_code == 200, sig.text
        sig_body = sig.json()

        trd = client.get("/api/trading/portfolio/overview")
        assert trd.status_code == 200, trd.text
        # 只比对本地模拟盘这一张卡；测试库里可能有其它券商账户影响汇总
        card = next(
            a
            for a in trd.json()["accounts"]
            if a.get("broker") == "local_paper" and a.get("data_status") == "AVAILABLE"
        )
        snap = card["latest_snapshot"]

        assert float(sig_body["cash"]) == pytest.approx(float(snap["available_cash"]), abs=0.01)
        assert float(sig_body["holdings_value"]) == pytest.approx(float(snap["holdings_value"]), abs=0.01)
        assert float(sig_body["total_nav"]) == pytest.approx(float(snap["total_equity"]), abs=0.01)
    finally:
        db = SessionLocal()
        try:
            db.query(PortfolioHolding).filter_by(symbol="NVDA").delete()
            db.commit()
        finally:
            db.close()


def test_t3_18f_po3_levels_expose_only_real_structure(client, provider_harness, e2e_helpers):
    """PO3 结构位必须来自真实 K 线；样本不足或标的非法时如实失败。"""
    e2e_helpers.clear_runtime_caches()
    resp = client.get("/api/market/po3-levels/NVDA")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True, body
    assert body["levels"], body
    assert body["disclaimer_zh"] and "不是预测" in body["disclaimer_zh"]
    assert body["as_of"] and body["bars_used"] >= 30

    bars = client.get("/api/market/bars/NVDA", params={"interval": "1d", "period": "1y"}).json()
    assert isinstance(bars, list) and bars
    highs = [float(bar["high"]) for bar in bars]
    lows = [float(bar["low"]) for bar in bars]
    closes = [float(bar["close"]) for bar in bars]

    for level in body["levels"]:
        price = float(level["price"])
        assert price > 0
        assert level["role"] in ("support", "resistance", "pivot")
        assert 0 <= int(level["strength"]) <= 100
        assert any(abs(price - value) <= 0.05 for value in highs + lows + closes), level

    bad = client.get("/api/market/po3-levels/NOT_A_SYMBOL")
    assert bad.status_code in (400, 422), bad.text


def test_t3_19_f14_x_f16_config_llm_resolution_and_mask_secret_isolation(client, monkeypatch, provider_harness, e2e_helpers):
    from config import mask_secret

    # 1. Without key -> deterministic brief
    r_nokey = client.get("/api/research/NVDA")
    assert r_nokey.status_code == 200
    assert r_nokey.json()["generation_mode"] == "deterministic_evidence_brief"
    assert r_nokey.json()["ai_interpretation"] is None

    # 2. Configure key via env -> mask_secret hides it, LLM synthesizes cleanly, zero leakage anywhere
    canary = "sk-t319-config-isolation-canary-777888"
    assert canary not in mask_secret(canary)
    e2e_helpers.configure_llm_env(monkeypatch, api_key=canary)
    provider_harness.llm_mode = "ok"

    r_llm = client.get("/api/research/NVDA?refresh=true")
    assert r_llm.status_code == 200
    assert r_llm.json()["generation_mode"] == "llm_synthesized"
    assert r_llm.json()["ai_interpretation"] is not None
    assert canary not in r_llm.text
    assert canary not in client.get("/api/settings/health").text
    assert canary not in client.get("/api/settings/config").text


def test_t3_20_f15_x_f17_clean_repo_full_api_parity(client, e2e_helpers):
    assert not (e2e_helpers.BACKEND_DIR / "app").exists()
    assert not (e2e_helpers.BACKEND_DIR / "adapters" / "engine_bridges.py").exists()

    get_routes = [
        "/",
        "/api/market/overview",
        "/api/market/quote/NVDA",
        "/api/market/quotes?symbols=NVDA,AAPL",
        "/api/market/bars/NVDA?period=6mo",
        "/api/market/status",
        "/api/scoring/evaluate/NVDA",
        "/api/scoring/history/NVDA",
        "/api/screener/universe",
        "/api/signals/active",
        "/api/signals/portfolio",
        "/api/backtest/strategies",
        "/api/settings/health",
        "/api/settings/adapters",
        "/api/settings/config",
        "/api/research/NVDA",
    ]
    for route in get_routes:
        res = client.get(route)
        assert res.status_code == 200, f"GET {route} failed with {res.status_code}: {res.text}"

    scr = client.post("/api/screener/scan", json={})
    assert scr.status_code == 200 and scr.json()["items"][0]["score_method"] == "measured_v2"
