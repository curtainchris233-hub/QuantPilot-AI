"""Tests for QuantPilot AI v5.4:
- Indicator V2 K-line chart overlay bar-date alignment (`POST /api/engine/indicators/preview` with causal chart bars)
- Symbol-scoped & replay-cutoff-safe V5.3 Formal Signal Ledger overlay (`GET /api/engine/formal-signals?symbol=...&before_or_on_date=...`)
- Sub-pane (`overlay=False`) and main-overlay (`overlay=True`) Indicator V2 schema guarantees
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from typing import Any, Dict, List
from uuid import uuid4

from fastapi.testclient import TestClient

from engine.dsl_compiler import compile_strategy_dsl
from engine.evidence_provenance import build_strategy_evidence_envelope
from engine.factors import record_research_trial
from engine.risk_overlay import RiskOverlayConfig
from main import app


def _make_chart_bars(
    *,
    n: int = 80,
    start_price: float = 120.0,
    drift: float = 0.003,
    intraday: bool = False,
) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    cur = date(2025, 2, 3)
    px = float(start_price)
    i = 0
    while len(bars) < n:
        if cur.weekday() < 5:
            ret = drift + math.sin(i * 0.35) * 0.015
            o = px * (1.0 - 0.002 * math.cos(i * 0.25))
            c = max(2.0, o * (1.0 + ret))
            hi = max(o, c) * 1.01
            lo = min(o, c) * 0.99
            lbl = f"{cur.isoformat()} 15:00" if intraday else cur.isoformat()
            bars.append(
                {
                    "date": lbl,
                    "open": round(o, 4),
                    "high": round(hi, 4),
                    "low": round(lo, 4),
                    "close": round(c, 4),
                    "volume": 5_000_000.0,
                }
            )
            px = c
            i += 1
        cur += timedelta(days=1)
    return bars


def test_indicator_v2_preview_aligns_bar_dates_and_causal_replay_slice():
    client = TestClient(app)
    full_bars = _make_chart_bars(n=80, start_price=110.0)

    # 1. Main-chart overlay indicator (`01_signal_forge_multi_confluence`)
    r_main = client.post(
        "/api/engine/indicators/preview",
        json={
            "symbol": "NVDA",
            "interval": "1d",
            "template_id": "01_signal_forge_multi_confluence",
            "bars": full_bars,
        },
    )
    assert r_main.status_code == 200, r_main.text
    body = r_main.json()
    assert body["symbol"] == "NVDA"
    assert body["bar_count"] == 80
    assert len(body["bar_dates"]) == 80
    assert body["bar_dates"][0] == full_bars[0]["date"]
    assert body["bar_dates"][-1] == full_bars[-1]["date"]
    assert len(body["plots"]) >= 2
    for plot in body["plots"]:
        assert plot["overlay"] is True
        assert len(plot["values"]) == 80

    # 2. Truncated historical replay slice (first 50 bars) must never leak dates after bar 49
    replay_bars = full_bars[:50]
    cutoff_date = replay_bars[-1]["date"]
    r_replay = client.post(
        "/api/engine/indicators/preview",
        json={
            "symbol": "NVDA",
            "interval": "1d",
            "template_id": "01_signal_forge_multi_confluence",
            "bars": replay_bars,
        },
    )
    assert r_replay.status_code == 200, r_replay.text
    rep = r_replay.json()
    assert rep["bar_count"] == 50
    assert rep["bar_dates"][-1] == cutoff_date
    for sig in rep["signals"]:
        assert sig["bar_label"] <= cutoff_date
        assert 0 <= int(sig["bar_index"]) < 50

    # 3. Sub-pane indicator (`02_ttm_squeeze_momentum`) returns overlay=False plots aligned 1:1 with intraday labels
    intra_bars = _make_chart_bars(n=60, start_price=200.0, intraday=True)
    r_sub = client.post(
        "/api/engine/indicators/preview",
        json={
            "symbol": "AAPL",
            "interval": "60m",
            "template_id": "02_ttm_squeeze_momentum",
            "bars": intra_bars,
        },
    )
    assert r_sub.status_code == 200, r_sub.text
    sub_body = r_sub.json()
    assert sub_body["symbol"] == "AAPL"
    assert sub_body["bar_dates"][-1].endswith("15:00")
    assert any(p["overlay"] is False and len(p["values"]) == 60 for p in sub_body["plots"])


def test_formal_signals_symbol_filter_and_replay_cutoff_isolation():
    client = TestClient(app)

    dsl_code = json.dumps(
        {
            "name_zh": "V54图表信号叠加测试策略",
            "universe": "group:02｜半导体与存储",
            "rebalance": "weekly",
            "top_n": 1,
            "weight_scheme": "equal",
            "filter": "close > 0",
            "order_by": "rank(ret_5d)",
        },
        ensure_ascii=False,
    )
    compiled = compile_strategy_dsl(dsl_code)
    oos = {
        "total_return_pct": 18.4,
        "sharpe_ratio": 1.25,
        "max_drawdown_pct": 9.2,
        "trade_count": 42,
        "dsr_pct": 95.0,
        "pbo": 0.21,
        "stress_2x_return_pct": 4.6,
        "lookahead_flips": 0,
    }
    holdout = {
        "total_return_pct": 7.6,
        "sharpe_ratio": 1.05,
        "max_drawdown_pct": 5.4,
        "trade_count": 22,
    }
    dataset_scope_fingerprint = f"scope-{compiled.code_hash[:26]}"
    evidence_config = {
        "config_version": 1,
        "initial_capital": 100000.0,
        "interval": "1d",
    }
    evidence = record_research_trial(
        run_kind="EVOLUTION_SEARCH",
        name_zh="V54 服务端准入证据",
        kind="dsl_cross_section",
        code_hash=compiled.code_hash,
        universe_ref="group:02｜半导体与存储",
        dataset_fingerprint=dataset_scope_fingerprint,
        holdout_window_key=f"v54-formal-evidence|{uuid4()}",
        holdout_unsealed=True,
        status="SUCCEEDED",
        metrics=build_strategy_evidence_envelope(
            kind="dsl_cross_section",
            code_hash=compiled.code_hash,
            params={},
            interval="1d",
            oos_metrics=oos,
            holdout_metrics=holdout,
            full_metrics=oos,
            dataset_scope_fingerprint=dataset_scope_fingerprint,
            dataset_content_fingerprint="c" * 64,
            data_source="SERVER_MARKET_DATA",
            data_as_of="2026-01-30",
            evidence_config=evidence_config,
            execution_config={
                "config_version": 1,
                "kind": "dsl_cross_section",
                "interval": "1d",
                "initial_capital": 100000.0,
                "max_single_weight": 0.35,
                "stop_loss_pct": None,
                "realistic_costs": True,
                "cost_multiplier": 1.0,
                "warmup_bars": 30,
                "rebalance": "weekly",
                "top_n": 1,
                "weight_scheme": "equal",
                "risk_overlay": RiskOverlayConfig().to_dict(),
                "benchmark_symbol": "QQQ",
            },
            universe_symbols=["NVDA", "AVGO", "AMD"],
        ),
    )
    assert evidence["experiment_uid"], evidence
    r_ver = client.post(
        "/api/engine/versions",
        json={
            "kind": "dsl_cross_section",
            "name_zh": "V54图表信号叠加测试策略",
            "source_code": dsl_code,
            # 正式提醒要求服务端可复核的完整证据。
            "evidence_run_id": evidence["experiment_uid"],
        },
    )
    assert r_ver.status_code == 200, r_ver.text
    ver_id = r_ver.json()["id"]

    r_dep = client.post(
        "/api/engine/deployments",
        json={
            "version_id": ver_id,
            "name_zh": "V54正式提醒测试部署",
            "mode": "FORMAL_NOTIFY",
        },
    )
    assert r_dep.status_code == 200, r_dep.text
    dep_id = r_dep.json()["id"]

    try:
        # Construct bars where NVDA leads first, then AVGO overtakes NVDA later so multiple dates & symbols emit signals
        nvda_bars = _make_chart_bars(n=75, start_price=100.0, drift=0.008)
        avgo_bars = _make_chart_bars(n=75, start_price=100.0, drift=0.001)
        # Boost AVGO strongly in the last 10 bars so weekly top_n=1 switches from NVDA to AVGO
        for idx in range(65, 75):
            avgo_bars[idx]["open"] = round(avgo_bars[idx - 1]["close"] * 1.01, 4)
            avgo_bars[idx]["close"] = round(avgo_bars[idx]["open"] * 1.045, 4)
            avgo_bars[idx]["high"] = round(avgo_bars[idx]["close"] * 1.01, 4)
            avgo_bars[idx]["low"] = round(avgo_bars[idx]["open"] * 0.99, 4)

        r_step = client.post(
            f"/api/engine/deployments/{dep_id}/step",
            json={
                "bars_by_symbol": {"NVDA": nvda_bars, "AVGO": avgo_bars},
                "lookback_bars": 25,
            },
        )
        assert r_step.status_code == 200, r_step.text
        assert r_step.json()["new_signals_count"] >= 2

        # Query symbol-scoped signals for NVDA: must NEVER contain AVGO signals
        r_nvda = client.get(
            "/api/engine/formal-signals",
            params={"deployment_id": dep_id, "symbol": "nvda"},
        )
        assert r_nvda.status_code == 200, r_nvda.text
        nvda_items = r_nvda.json()["items"]
        assert len(nvda_items) >= 1
        assert all(it["symbol"] == "NVDA" and it["signal_uid"].startswith("sig_") for it in nvda_items)

        # Query symbol-scoped signals for AVGO: must NEVER contain NVDA signals
        r_avgo = client.get(
            "/api/engine/formal-signals",
            params={"deployment_id": dep_id, "symbol": "AVGO"},
        )
        assert r_avgo.status_code == 200, r_avgo.text
        avgo_items = r_avgo.json()["items"]
        assert len(avgo_items) >= 1
        assert all(it["symbol"] == "AVGO" for it in avgo_items)

        # Causal replay cutoff filter: `before_or_on_date` hides future signals emitted after the replay cutoff
        earliest_nvda_date = min(it["bar_date"] for it in nvda_items)
        latest_nvda_date = max(it["bar_date"] for it in nvda_items)
        if earliest_nvda_date < latest_nvda_date:
            r_cut = client.get(
                "/api/engine/formal-signals",
                params={
                    "deployment_id": dep_id,
                    "symbol": "NVDA",
                    "before_or_on_date": earliest_nvda_date,
                },
            )
            assert r_cut.status_code == 200, r_cut.text
            cut_items = r_cut.json()["items"]
            assert len(cut_items) >= 1
            assert all(it["bar_date"] <= earliest_nvda_date for it in cut_items)
    finally:
        client.patch(f"/api/engine/deployments/{dep_id}", json={"is_archived": True})
        client.patch(f"/api/engine/versions/{ver_id}", json={"is_archived": True})
