"""QuantPilot AI v4.6.0 Market Intelligence & Human-First UX Verification Suite (`A49–A78`).

Covers every verifiable backend contract introduced in v4.6.0:
- Data source capability/tiering (`S0/S1/S2/S3`) & honest unlicensed paid degradation (`A49–A50, A70`)
- Versioned themes with constituent evidence & duplicate-exposure warnings (`A51–A52`)
- Point-in-Time (`PIT`) MarketIntelligenceEvent contract & zero-lookahead cutoff (`A53–A54`)
- Multi-horizon theme rotation, RS vs benchmark, breadth, concentration & coverage guard (`A55–A56`)
- Same-slot intraday RVOL (never partial-vs-full-day), MAD/ATR anomaly & OBSERVATION guard (`A57–A59`)
- SEC EDGAR filings, Form 4 open-market vs grant/RSU/tax/10b5-1 separation, A/H links, honest consensus (`A60–A62`)
- Structured Industry KPI dictionary (`A63`)
- News entity disambiguation (`SpaceX/TSLA`, `PacSun/NVDA`) & syndicate clustering (`A64`)
- Lag-aware FINRA Short Interest vs Short Sale Volume vs delayed Weekly ATS (`A66–A67`)
- Isolated RESEARCH_CANDIDATE intelligence factors & zero-leakage check (`A73–A74`)
- Plain-Chinese 6-part 3-minute Daily Report digest (`A75`)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_gateway.source_registry import build_data_source_catalog_report
from decision.daily_report import build_plain_intelligence_digest, _render_markdown
from intelligence.anomaly_radar import (
    analyze_symbol_bars_for_anomaly,
    compute_same_slot_rvol,
    filter_events_as_of,
    make_pit_intelligence_event,
)
from intelligence.company_events import (
    build_official_disclosure_links,
    classify_form4_transaction,
    get_company_events_intelligence,
    parse_form4_xml,
)
from intelligence.industry_kpi import get_industry_kpis
from intelligence.news_service import classify_symbol_relation, cluster_news_items
from intelligence.sector_rotation import compute_theme_rotation_from_series
from intelligence.short_otc import build_short_otc_report
from intelligence.themes import (
    THEME_VERSION,
    VERSIONED_THEMES,
    compute_theme_overlap_warnings,
    get_symbol_themes,
    list_versioned_themes,
)
from main import app
from strategy_lab.factors import (
    FACTOR_CATALOG,
    INTELLIGENCE_CANDIDATE_FACTORS,
    compute_intelligence_candidate_frame,
    list_intelligence_candidate_factors,
    verify_intelligence_candidates_zero_leakage,
)


def _synthetic_bars(n: int = 45, spike_last_day: bool = False) -> list[dict]:
    rng = np.random.default_rng(42)
    bars = []
    price = 100.0
    for i in range(n):
        ret = float(rng.normal(0.001, 0.012))
        vol = float(1_000_000 + rng.normal(0, 80_000))
        o = price * (1.0 + float(rng.normal(0.0, 0.003)))
        c = price * (1.0 + ret)
        if spike_last_day and i == n - 1:
            o = price * 1.045  # +4.5% overnight gap
            c = price * 1.095  # +9.5% surge
            vol = 3_100_000.0  # ~3.1x volume surge
        h = max(o, c) * 1.01
        l = min(o, c) * 0.99
        bars.append(
            {
                "time": f"2026-03-{(i % 28) + 1:02d}",
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(l, 4),
                "close": round(c, 4),
                "volume": max(100.0, round(vol, 2)),
            }
        )
        price = c
    return bars


# ---------------------------------------------------------------------------
# A49-A50 & A70: Data Source Registry & Unlicensed Paid Honesty
# ---------------------------------------------------------------------------
def test_a49_a50_source_registry_tiers_and_unlicensed_honesty():
    report = build_data_source_catalog_report(
        gateway_health={"yahoo": {"status": "HEALTHY"}},
        include_private=True,
    )
    assert report["counts"]["display_authorized"] == 0
    assert report["counts"]["prohibited"] >= 1
    assert report["counts"]["unlicensed_paid"] >= 3

    by_id = {s["source_id"]: s for s in report["sources"]}
    assert by_id["sec_edgar"]["tier"] == "S0"
    assert by_id["sec_edgar"]["authorization_status"] == "NOT_VERIFIED"
    assert by_id["sec_edgar"]["public_display_allowed"] is False
    assert by_id["sec_edgar"]["available"] is False
    assert by_id["sec_edgar"]["formal_signal_eligible"] is False
    assert by_id["yahoo_finance"]["authorization_status"] == "PROHIBITED"
    assert by_id["yahoo_finance"]["public_display_allowed"] is False
    assert by_id["tencent_cn_hk"]["authorization_status"] == "NOT_VERIFIED"
    assert by_id["tencent_cn_hk"]["public_display_allowed"] is False
    assert by_id["USER_IMPORTED"]["tier"] == "S3"
    assert by_id["USER_IMPORTED"]["access_scope"] == "LOCAL_PRIVATE"
    assert by_id["USER_IMPORTED"]["formal_signal_eligible"] is False

    # Paid feeds MUST honestly degrade as UNAVAILABLE with zero fabrication
    for paid_id in ("opra_live_options_flow", "sip_tick_orderflow", "institutional_analyst_consensus"):
        assert by_id[paid_id]["entitlement"] == "UNAVAILABLE"
        assert by_id[paid_id]["available"] is False
        assert "未接入" in by_id[paid_id]["delay_label_zh"] or "未接入" in by_id[paid_id]["plain_summary_zh"]


# ---------------------------------------------------------------------------
# A51-A52: Versioned Themes & Duplicate Exposure Warnings
# ---------------------------------------------------------------------------
def test_a51_a52_themes_versioned_with_evidence_and_overlap_warning():
    themes = list_versioned_themes()
    assert len(themes) >= 6
    assert all(t["version"] == THEME_VERSION for t in themes)
    assert all(len(t["constituents"]) >= 5 for t in themes)
    for t in themes:
        for c in t["constituents"]:
            assert c["evidence_zh"], f"Missing evidence for {c['symbol']}"

    nvda_themes = get_symbol_themes("NVDA")
    assert any(x["theme_id"] == "ai_infra" for x in nvda_themes)

    # Holding NVDA + AVGO + MSFT + SMCI concentrates into AI Infra
    warnings = compute_theme_overlap_warnings(["NVDA", "AVGO", "MSFT", "SMCI"])
    assert len(warnings) >= 1
    assert warnings[0]["theme_id"] == "ai_infra"
    assert warnings[0]["severity"] == "HIGH"
    assert "一起波动" in warnings[0]["plain_warning_zh"]


# ---------------------------------------------------------------------------
# A53-A54: Point-in-Time Event Contract & Zero-Lookahead Cutoff
# ---------------------------------------------------------------------------
def test_a53_a54_pit_event_zero_lookahead_filter():
    ev_past = make_pit_intelligence_event(
        symbol="NVDA",
        event_type="VOLUME_PRICE_ANOMALY",
        title_zh="NVDA 放量",
        plain_summary_zh="成交量明显放大。",
        event_time_utc="2026-04-01T20:00:00Z",
        published_at_utc="2026-04-01T20:05:00Z",
        ingested_at_utc="2026-04-01T20:06:00Z",
        available_at_utc="2026-04-01T20:06:00Z",
    )
    ev_future = make_pit_intelligence_event(
        symbol="NVDA",
        event_type="SEC_FILING",
        title_zh="NVDA 未来公告",
        plain_summary_zh="应在截止时间后不可见。",
        event_time_utc="2026-04-02T14:00:00Z",
        published_at_utc="2026-04-02T21:00:00Z",
        ingested_at_utc="2026-04-02T21:05:00Z",
        available_at_utc="2026-04-02T21:05:00Z",
    )
    assert ev_past["research_state"] == "OBSERVATION"
    assert ev_past["is_formal_signal"] is False

    visible = filter_events_as_of([ev_past, ev_future], as_of_utc="2026-04-02T12:00:00Z")
    assert [e["event_id"] for e in visible] == [ev_past["event_id"]]


# ---------------------------------------------------------------------------
# A55-A56: Multi-Horizon Rotation, Breadth, Concentration & Coverage Honesty
# ---------------------------------------------------------------------------
def test_a55_a56_rotation_rs_breadth_and_coverage_honesty_guard():
    # Build deterministic 10-day close series:
    # SPY +2.0% over 5d
    # storage: 6/7 members up +8% to +12% -> broad rally, eligible, high RS
    # optical: ONLY 1/7 member present (+50%!) -> MUST BE INELIGIBLE (never fake #1!)
    # power: 1 giant winner (+25%) and 6 flat/down -> few leaders / mixed
    series = {"SPY": [100.0] * 5 + [100.4, 100.8, 101.2, 101.6, 102.0]}

    for sym, mult in [("MU", 1.12), ("WDC", 1.10), ("STX", 1.09), ("NTAP", 1.08), ("PSTG", 1.07), ("603986.SH", 1.06), ("688525.SH", 1.05)]:
        series[sym] = [100.0] * 5 + [101.0, 102.0, 103.0, 104.0, round(100.0 * mult, 2)]

    # Optical has ONLY 1 valid stock soaring +50% — coverage 1/7 = 14.3% < 60%
    series["ANET"] = [100.0] * 5 + [110.0, 120.0, 130.0, 140.0, 150.0]

    # Power has 1 huge leader (+30%) while rest are flat/slightly negative
    series["CEG"] = [100.0] * 5 + [105.0, 110.0, 115.0, 122.0, 130.0]
    for sym, end in [("VST", 99.5), ("GEV", 99.8), ("NRG", 99.0), ("NEE", 100.1), ("600900.SH", 99.7), ("601985.SH", 99.6)]:
        series[sym] = [100.0] * 5 + [100.0, 100.0, 100.0, 100.0, end]

    res = compute_theme_rotation_from_series(series, horizon="5d", include_sectors=False)
    by_id = {t["theme_id"]: t for t in res["themes"]}

    # Coverage guard: optical MUST NOT be ranked #1 despite +50% single stock!
    assert by_id["optical"]["eligible_for_ranking"] is False
    assert by_id["optical"]["rank"] is None
    assert by_id["optical"]["quality_status"] == "DEGRADED"
    assert "样本不足" in by_id["optical"]["plain_summary_zh"]

    # Storage has 100% coverage & broad rally -> ranked #1
    assert by_id["storage"]["eligible_for_ranking"] is True
    assert by_id["storage"]["rank"] == 1
    assert by_id["storage"]["breadth"]["advancing"] == 7
    assert by_id["storage"]["breadth_pattern"] == "BROAD_RALLY"
    assert by_id["storage"]["relative_strength_pct"] == round(by_id["storage"]["equal_weight_return_pct"] - 2.0, 2)

    # Power concentration: top-3 accounts for nearly 100% of positive gains
    assert by_id["power"]["eligible_for_ranking"] is True
    assert by_id["power"]["top3_contribution_pct"] is not None
    assert by_id["power"]["top3_contribution_pct"] >= 90.0


# ---------------------------------------------------------------------------
# A57-A59: Same-Slot RVOL, Abnormal Move/Gap & Observation Isolation
# ---------------------------------------------------------------------------
def test_a57_same_slot_intraday_rvol_never_uses_full_day_denominator():
    # Half-day session volume = 800k; historical same-slot (first half) median = 400k -> true RVOL = 2.0x!
    # (A naive bug dividing 800k by full-day 1,200k would falsely say 0.67x shrink!)
    res = compute_same_slot_rvol(
        current_cum_volume=800_000,
        historical_same_slot_volumes=[380_000, 410_000, 400_000, 390_000, 420_000, 400_000],
        is_partial_session=True,
        slot_label_zh="开盘前 2 小时",
    )
    assert res["rvol"] == 2.0
    assert res["rvol_basis"] == "SAME_SLOT_INTRADAY"
    assert "开盘前 2 小时" in res["plain_zh"]
    assert res["volume_level_zh"] == "明显放量"


def test_a58_a59_anomaly_radar_detects_surge_and_enforces_observation_only():
    bars = _synthetic_bars(n=40, spike_last_day=True)
    ev = analyze_symbol_bars_for_anomaly("NVDA", bars)
    assert ev is not None
    assert ev["is_notable"] is True
    assert ev["research_state"] == "OBSERVATION"
    assert ev["is_formal_signal"] is False
    assert "不是买入或卖出指令" in ev["plain_disclaimer_zh"]
    assert ev["technical_metrics"]["rvol"] >= 2.5
    assert ev["technical_metrics"]["gap_pct"] >= 3.0
    assert "放量" in ev["tags_zh"]


# ---------------------------------------------------------------------------
# A60-A62: SEC Form 4 Separation, Official Links & Honest Analyst Consensus
# ---------------------------------------------------------------------------
def test_a61_form4_separates_open_market_from_grants_tax_and_10b5_1():
    p_buy = classify_form4_transaction("P", shares=10_000, price_per_share=120.0)
    assert p_buy["is_open_market"] is True
    assert p_buy["is_discretionary"] is True
    assert p_buy["direction"] == "BUY"
    assert "自掏腰包" in p_buy["label_zh"]

    grant = classify_form4_transaction("A", shares=50_000, price_per_share=0.0)
    assert grant["is_open_market"] is False
    assert grant["is_discretionary"] is False
    assert "非自掏腰包" in grant["label_zh"]

    tax = classify_form4_transaction("F", shares=12_000, price_per_share=120.0)
    assert tax["is_open_market"] is False
    assert "代扣税" in tax["label_zh"]

    preset_sale = classify_form4_transaction("S", shares=20_000, price_per_share=125.0, is_10b5_1_plan=True)
    assert preset_sale["is_open_market"] is True
    assert preset_sale["is_discretionary"] is False
    assert "10b5-1" in preset_sale["label_zh"]

    sample_xml = b"""<?xml version="1.0"?>
    <ownershipDocument>
      <aff10b5One>1</aff10b5One>
      <reportingOwner>
        <reportingOwnerId><rptOwnerName>Jane Doe</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship><officerTitle>CFO</officerTitle></reportingOwnerRelationship>
      </reportingOwner>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <transactionDate><value>2026-03-15</value></transactionDate>
          <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>5000</value></transactionShares>
            <transactionPricePerShare><value>130.5</value></transactionPricePerShare>
          </transactionAmounts>
        </nonDerivativeTransaction>
        <nonDerivativeTransaction>
          <transactionDate><value>2026-03-15</value></transactionDate>
          <transactionCoding><transactionCode>F</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>1200</value></transactionShares>
            <transactionPricePerShare><value>130.5</value></transactionPricePerShare>
          </transactionAmounts>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
    </ownershipDocument>"""
    parsed = parse_form4_xml(sample_xml, filing_date="2026-03-17")
    assert len(parsed) == 2
    assert parsed[0]["is_10b5_1_plan"] is True
    assert parsed[0]["is_discretionary"] is False
    assert parsed[1]["direction"] == "TAX_WITHHOLDING"
    assert parsed[1]["is_open_market"] is False


def test_a60_a62_official_links_and_zero_fabricated_consensus():
    cn_links = build_official_disclosure_links("600519.SH")
    assert any("cninfo.com.cn" in l["url"] for l in cn_links)
    hk_links = build_official_disclosure_links("0700.HK")
    assert any("hkexnews.hk" in l["url"] for l in hk_links)

    # Mock network so test runs instantaneously offline
    with patch("intelligence.company_events._get_sec_cik_map", side_effect=RuntimeError("offline")):
        res = get_company_events_intelligence("NVDA", public_only=False)
    assert res["analyst_consensus"]["status"] == "UNAVAILABLE"
    assert res["public_display_allowed"] is False
    assert res["source_authorization_status"] == "NOT_VERIFIED"
    assert res["analyst_consensus"]["target_price_mean"] is None
    assert res["analyst_consensus"]["consensus_eps"] is None
    assert "不会编造" in res["analyst_consensus"]["plain_note_zh"]


# ---------------------------------------------------------------------------
# A63: Structured Verifiable Industry KPI Dictionary
# ---------------------------------------------------------------------------
def test_a63_industry_kpi_dictionary():
    all_kpis = get_industry_kpis()
    assert all_kpis["count"] >= 3
    storage_kpis = get_industry_kpis(theme_id="storage")
    assert storage_kpis["count"] == 1
    item = storage_kpis["items"][0]
    assert item["source_url"].startswith("https://")
    assert item["unit_zh"]
    assert item["plain_takeaway_zh"]


# ---------------------------------------------------------------------------
# A64: Entity Disambiguation (SpaceX/TSLA, PacSun/NVDA) & News Clustering
# ---------------------------------------------------------------------------
def test_a64_news_entity_disambiguation_and_syndicate_clustering():
    rel_spacex, reason_spacex = classify_symbol_relation(
        "TSLA",
        "SpaceX Starship completes orbital test flight as Elon Musk celebrates milestone",
        "SpaceX launched its next-gen Starship rocket from Texas today.",
        related_symbols=["TSLA"],
    )
    assert rel_spacex == "UNVERIFIED"
    assert "主体消歧" in reason_spacex

    rel_pacsun, _ = classify_symbol_relation(
        "NVDA",
        "PacSun expands summer apparel stores across malls",
        "Retail chain PacSun announced new clothing collaborations.",
        related_symbols=[],
    )
    assert rel_pacsun == "UNVERIFIED"

    # Real Tesla story still matches DIRECT_ENTITY!
    rel_tsla, _ = classify_symbol_relation(
        "TSLA",
        "Tesla delivers record Model Y volume in Q1",
        "Tesla (TSLA) reported strong quarterly vehicle deliveries.",
    )
    assert rel_tsla == "DIRECT_ENTITY"

    # Syndicate deduplication collapses wire copies into 1 cluster
    clustered = cluster_news_items(
        [
            {"news_id": "1", "title": "NVIDIA launches new Blackwell Ultra chip - Reuters", "source": "Reuters", "symbols": ["NVDA"], "relation_type": "DIRECT_ENTITY"},
            {"news_id": "2", "title": "NVIDIA launches new Blackwell Ultra chip | Yahoo Finance", "source": "Yahoo Finance", "symbols": ["NVDA"], "relation_type": "DIRECT_ENTITY"},
            {"news_id": "3", "title": "Federal Reserve holds interest rates steady", "source": "Bloomberg", "symbols": [], "relation_type": "UNVERIFIED"},
        ]
    )
    assert len(clustered) == 2
    assert clustered[0]["cluster_size"] == 2
    assert "Yahoo Finance" in clustered[0]["other_sources"]
    assert clustered[0]["relevance_label_zh"] == "直接相关"


# ---------------------------------------------------------------------------
# A66-A67: FINRA Short Interest vs Short Sale Volume vs Delayed Weekly ATS
# ---------------------------------------------------------------------------
def test_a66_a67_finra_short_and_ats_strict_separation():
    us_rep = build_short_otc_report(
        "NVDA",
        short_percent_of_float=1.8,
        short_ratio_days_to_cover=1.2,
        daily_short_sale_volume_ratio=44.5,
        weekly_ats_share_pct=38.2,
        weekly_ats_week_ending="2026-03-06",
        weekly_ats_lag_weeks=2,
    )
    assert us_rep["applicable"] is True
    assert us_rep["short_interest"]["metric_kind"] == "STOCK_BI_MONTHLY"
    assert us_rep["short_sale_volume"]["metric_kind"] == "FLOW_DAILY"
    assert us_rep["short_sale_volume"]["is_net_short_opening"] is False
    assert us_rep["weekly_ats"]["is_realtime_dark_pool"] is False
    assert us_rep["weekly_ats"]["official_lag_weeks"] >= 2
    assert "实时暗池" in us_rep["weekly_ats"]["plain_definition_zh"]

    cn_rep = build_short_otc_report("600519.SH")
    assert cn_rep["applicable"] is False
    assert cn_rep["quality_status"] == "NOT_APPLICABLE"


# ---------------------------------------------------------------------------
# A73-A74: Intelligence Candidate Factor Isolation & Zero-Leakage Check
# ---------------------------------------------------------------------------
def test_a73_a74_candidate_factors_isolated_and_zero_leakage():
    # Core FACTOR_CATALOG remains strictly untouched (12 clean-room factors)
    assert len(FACTOR_CATALOG) == 12
    assert len(INTELLIGENCE_CANDIDATE_FACTORS) == 3

    meta = list_intelligence_candidate_factors()
    assert all(m["lifecycle_stage"] == "RESEARCH_CANDIDATE" for m in meta)
    assert all(m["mutates_formal_scoring"] is False for m in meta)

    bars = _synthetic_bars(n=80, spike_last_day=True)
    frame = compute_intelligence_candidate_frame(bars)
    assert list(frame.columns) == list(INTELLIGENCE_CANDIDATE_FACTORS.keys())
    assert frame.notna().sum().min() >= 40

    leak_res = verify_intelligence_candidates_zero_leakage(bars, cutoff_index=-12)
    assert leak_res["passed"] is True
    assert leak_res["leaks"] == {}


# ---------------------------------------------------------------------------
# A75: Daily Report 6-Part Plain-Chinese Digest
# ---------------------------------------------------------------------------
def test_a75_daily_report_plain_six_section_digest():
    fake_report = {
        "date_bjt": "2026-04-10",
        "generated_at_bjt": "2026-04-10 08:00:00 BJT",
        "calendar_mode": "TRADING_DAY",
        "counts": {"l1": 0, "l2": 1, "l3": 3, "evaluated": 12},
        "failed_signals": [],
        "three_minute_conclusion": {
            "headline": "美股科技温和偏强，AI 算力主线领涨，建议按计划分批跟踪。",
            "bullets": ["标普与纳指小幅收红", "暂无紧急持仓止损风险"],
            "provenance": {"source": "multi", "as_of": "08:00", "basis": "实测", "risks": "波动", "invalidation": "破位"},
        },
        "markets": [],
        "macro": {"metrics": [], "headlines": [], "provenance": {"source": "fed", "as_of": "08:00", "basis": "实测", "risks": "-", "invalidation": "-"}},
        "sectors": {
            "proxy_note": "ETF代理",
            "groups": [{"label_zh": "美股板块", "available": True, "leaders": [{"name": "科技", "symbol": "XLK", "change_percent": 1.8}], "laggards": [{"name": "能源", "symbol": "XLE", "change_percent": -0.9}]}],
            "provenance": {"source": "yf", "as_of": "08:00", "basis": "实测", "risks": "-", "invalidation": "-"},
        },
        "watchlist_changes": {"summary_zh": "平稳", "has_baseline": False, "provenance": {"source": "db", "as_of": "08:00", "basis": "-", "risks": "-", "invalidation": "-"}},
        "focus_picks": [],
        "focus_picks_empty_reason_zh": "今日无新增高胜率标的",
        "opportunities_and_risks": {"holdings_note_zh": "持仓稳健", "holding_risks": [], "l1_exits": [], "l1_empty_note_zh": "无", "l3_highlights": [{"symbol": "NVDA", "price": 135.0, "currency": "USD", "change_pct": 3.2, "composite_score": 78, "rationale": "成交量温和放大"}]},
        "event_calendar": {"macro_blackout_banner": None, "macro_events": [], "macro_note_zh": "无重磅", "earnings_upcoming": [{"symbol": "TSM", "days": 4, "action": "观察"}], "market_holidays": [], "onchain_and_policy_note": "现货风控"},
        "strategy_status": {"shadow": {"running_count": 1, "killed_count": 0}, "bots": {"running": 0, "total": 0}, "risk_policy": {"mode": "PAPER", "kill_switch_active": False}, "signal_ledger_30d": {}, "governance": {"formal_signals": [], "research_candidates_active": 2}},
        "action_plan": ["关注财报窗口"],
        "data_note": "所有数据均来自多源实测。",
    }
    digest = build_plain_intelligence_digest(fake_report)
    assert len(digest["plain_sections"]) == 6
    assert "观察提醒不是买卖指令" in digest["plain_sections"][3]["summary_zh"]
    fake_report["intelligence_brief_v46"] = digest
    md = _render_markdown(fake_report)
    assert "正常人三分钟速读清单" in md
    assert "1. 今日三分钟结论" in md
    assert "6. 数据来源与覆盖情况" in md


# ---------------------------------------------------------------------------
# FastAPI HTTP Contract Integration Tests for New /api/intelligence/* Routes
# ---------------------------------------------------------------------------
def test_v46_intelligence_http_routes_contract():
    client = TestClient(app)

    r_cat = client.get("/api/intelligence/data-catalog")
    assert r_cat.status_code == 200
    assert r_cat.json()["counts"]["display_authorized"] == 0
    assert r_cat.json()["counts"]["prohibited"] >= 1

    r_themes = client.get("/api/intelligence/themes?symbols=NVDA,AVGO,MSFT")
    assert r_themes.status_code == 200
    assert r_themes.json()["count"] >= 6
    assert len(r_themes.json()["overlap_warnings"]) >= 1

    r_kpi = client.get("/api/intelligence/industry-kpis?theme_id=ai_infra")
    assert r_kpi.status_code == 200
    assert r_kpi.json()["count"] == 1

    r_cand = client.get("/api/intelligence/candidate-factors")
    assert r_cand.status_code == 200
    assert r_cand.json()["lifecycle_stage"] == "RESEARCH_CANDIDATE"
    assert r_cand.json()["mutates_formal_scoring"] is False

    r_short = client.get("/api/intelligence/short-otc/600519.SH")
    assert r_short.status_code == 200
    assert r_short.json()["applicable"] is False

    # Mocked rotation & anomalies HTTP routes (fast, zero external network)
    sample_bars = _synthetic_bars(n=40, spike_last_day=True)
    with patch("intelligence.anomaly_radar.gateway.get_historical_bars", return_value=sample_bars):
        r_anom = client.get("/api/intelligence/anomalies?symbols=NVDA,AAPL&limit=5")
        assert r_anom.status_code == 200
        body = r_anom.json()
        assert body["research_state"] == "OBSERVATION"
        assert body["is_formal_signal"] is False
        assert len(body["items"]) == 2


def test_public_sample_watchlist_catalog_and_deferred_pulse_speed():
    from intelligence.workbench_service import (
        DEFAULT_STARTER_GROUPS,
        DEFAULT_STARTER_WATCHLIST,
        MAX_PULSE_LIVE_QUOTES,
        get_workbench_pulse,
    )

    assert 20 <= len(DEFAULT_STARTER_WATCHLIST) <= 64
    assert len(DEFAULT_STARTER_GROUPS) >= 6
    syms = {it["symbol"] for it in DEFAULT_STARTER_WATCHLIST}
    # Public sample covers US/HK/CN/Crypto without embedding a personal watchlist.
    for expected in ("AAPL", "MSFT", "NVDA", "SPY", "QQQ", "GLD", "TLT", "0700.HK", "600519.SH", "BTC-USDT", "ETH-USDT"):
        assert expected in syms, f"Missing expected watchlist symbol {expected}"
    assert all("公开示例" in str(group.get("description") or "") for group in DEFAULT_STARTER_GROUPS)

    # Verify get_workbench_pulse caps live quote calls at MAX_PULSE_LIVE_QUOTES + benchmarks (fast!)
    calls = []

    def _mock_quote(sym: str, force_refresh: bool = False):
        calls.append(sym)
        return {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": f"{sym} Co",
            "price": 120.0,
            "change": 2.4,
            "change_percent": 2.0,
            "currency": "USD",
            "quality_status": "DELAYED",
            "source": "mock",
            "updated_at": "2026-11-28T12:00:00Z",
        }

    with patch("intelligence.workbench_service.gateway.get_quote", side_effect=_mock_quote):
        pulse = get_workbench_pulse(refresh=True, public_only=True)

    wl_items = pulse["watchlist"]["items"]
    assert len(wl_items) == len(DEFAULT_STARTER_WATCHLIST)
    # Live quote loading is bounded; the rest are explicitly deferred.
    assert len(calls) <= MAX_PULSE_LIVE_QUOTES + 16
    live_count = sum(1 for it in wl_items if not it.get("quote_deferred"))
    deferred_count = sum(1 for it in wl_items if it.get("quote_deferred"))
    assert live_count == min(len(wl_items), MAX_PULSE_LIVE_QUOTES)
    assert deferred_count == max(0, len(wl_items) - MAX_PULSE_LIVE_QUOTES)
    # Every item retains its public display name.
    assert all(it.get("name") for it in wl_items)


def test_private_catalog_can_be_mounted_outside_the_repository(monkeypatch, tmp_path):
    import json

    from intelligence import workbench_service

    private_catalog = {
        "version": "private-test",
        "items": [
            {"symbol": "AAPL", "name": "Apple", "group": "私有测试组", "pinned": True},
            {"symbol": "0700.HK", "name": "腾讯控股", "group": "私有测试组", "pinned": False},
        ],
        "groups": [
            {"id": "private-test", "name": "私有测试组", "symbols": ["AAPL", "0700.HK"]}
        ],
    }
    path = tmp_path / "private-catalog.json"
    path.write_text(json.dumps(private_catalog, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("QP_PRIVATE_WATCHLIST_CATALOG", str(path))

    items, groups = workbench_service._load_default_watchlist_catalog()
    assert [item["symbol"] for item in items] == ["AAPL", "0700.HK"]
    assert [group["name"] for group in groups] == ["私有测试组"]

