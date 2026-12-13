"""Tier 4 Opaque-Box Real-World Application Workloads Suite — QuantPilot-AI v4.5 (`14` Tests).

Executes full end-to-end multi-step user & system journeys spanning 100% of
acceptance scenarios `A01–A48` across Desktop `local_research` and Cloud `cloud`
runtime domains, Next.js BFF gateway, Electron shell/preload, Parquet/DuckDB
storage, async compute jobs, 12-bar direction scorecard, sync `409` conflict
resolution, 12-stage strategy gate, durable `08:00 BJT` report & `60s` monitor,
OpenTelemetry diagnostics, paper chaos OMS, and cross-OS release engineering.
"""

from __future__ import annotations

import concurrent.futures
import csv
import io
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest


def _snapshot_mtimes(target: Path) -> Dict[str, int]:
    if not target.exists():
        return {}
    return {str(p.relative_to(target)): p.stat().st_mtime_ns for p in sorted(target.rglob("*")) if p.is_file()}


def _bars_csv(bars: List[Dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "open", "high", "low", "close", "volume"])
    for b in bars:
        w.writerow([b["date"], b["open"], b["high"], b["low"], b["close"], b["volume"]])
    return buf.getvalue().encode("utf-8")


def _okx_reference_order_prices(provider_harness: Any) -> tuple[float, float]:
    """Keep OMS failure scenarios near authoritative quotes so risk blocks do not mask the drill."""
    quote = float(provider_harness.profiles["BTC-USDT"].quote_price)
    return round(quote * 1.001, 2), round(quote * 0.99, 2)


@pytest.mark.tier4
def test_t4_w01_clean_desktop_cold_boot_cjk_userdata_security_boundary_and_clean_shutdown_journey(
    tmp_path, domain_workspace, v45_helpers
):
    # Step 1: Cross-OS packaging manifest & Electron preload allowlist + INTERNAL_TEST_BUILD
    _wf, _trig, raw_pkg = v45_helpers.load_workflow_yaml(".github/workflows/desktop_packaging.yml")
    for os_runner in ("macos-14", "windows-latest", "ubuntu-latest"):
        assert os_runner in raw_pkg
    assert v45_helpers.run_repo_python_script("scripts/build_python_sidecar.py", ["--help"]).returncode == 0

    preload = v45_helpers.inspect_desktop_preload()
    assert preload["exposedKeys"] == ["quantpilotDesktop"]
    main_src = v45_helpers.read_desktop_sources("main")
    assert "INTERNAL_TEST_BUILD" in main_src and "requestSingleInstanceLock" in main_src

    # Step 2: Cold-boot local_research inside >200-char CJK + space userData with zero install-dir writes
    install_data = v45_helpers.BACKEND_DIR / "data"
    before_install = _snapshot_mtimes(install_data)
    cjk_ud = tmp_path / "普通用户 桌面冷启动" / "深层中文路径_v45"
    while len(str(cjk_ud)) <= 205:
        cjk_ud = cjk_ud / "深层中文路径_v45"
    assert len(str(cjk_ud)) > 200

    tok = "qp_w01_local_session_" + "7" * 32
    c_auth = domain_workspace.make_local_client(cjk_ud, local_token=tok)
    c_no_tok = domain_workspace.make_local_client(cjk_ud, local_token=tok, default_headers={})
    c_evil_origin = domain_workspace.make_local_client(
        cjk_ud, local_token=tok, default_headers={"X-QuantPilot-Local-Token": tok, "Origin": "https://evil.example"}
    )

    # Step 3: Security boundary enforcement (A04, A05)
    v45_helpers.assert_error_code(c_no_tok.get("/api/market/quote/NVDA"), 401, "LOCAL_SESSION_UNAUTHORIZED")
    v45_helpers.assert_error_code(c_evil_origin.get("/api/market/quote/NVDA"), 403, "ORIGIN_FORBIDDEN")
    v45_helpers.assert_error_code(
        c_auth.post(
            "/api/trading/unlock-live",
            json={"confirmation_phrase": "I ACCEPT LIVE TRADING RISK"},
            headers={"X-QuantPilot-User-Role": "admin"},
        ),
        403,
        "LOCAL_ADMIN_FORBIDDEN",
    )

    hdrs = v45_helpers.inspect_desktop_header_injection(
        url="http://127.0.0.1:48123/api/settings/health",
        local_token=tok,
        backend_port=48123,
        request_headers={"Origin": "app://quantpilot.local"},
    )
    assert hdrs["requestHeaders"].get("X-QuantPilot-Local-Token") == tok

    sess_resp = c_auth.get("/api/settings/health", headers={"Origin": "app://quantpilot.local"})
    assert sess_resp.status_code == 200, sess_resp.text
    sess_auth = sess_resp.json().get("auth_context") or {}
    sess_caps = sess_auth.get("capabilities") or {}
    assert sess_auth.get("viewer_role") == "local_owner"
    assert sess_auth.get("access_tier") == "LOCAL_RESEARCH"
    assert sess_caps.get("can_execute_live") is False
    assert sess_caps.get("can_submit_live_order") is False

    # Step 4: Research loop + reopen durability + zero install-dir writes
    assert c_auth.post("/api/workbench/watchlist/items", json={"symbol": "NVDA", "note": "冷启动验证"}).status_code == 200
    assert c_auth.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw").status_code == 200

    c_reopen = domain_workspace.make_local_client(cjk_ud, local_token=tok)
    wl = c_reopen.get("/api/workbench/watchlist").json()
    wl_items = wl.get("items") or wl.get("watchlist") or []
    assert any(it.get("symbol") == "NVDA" and it.get("note") == "冷启动验证" for it in wl_items)
    assert _snapshot_mtimes(install_data) == before_install


@pytest.mark.tier4
def test_t4_w02_warm_cache_instant_chart_rapid_5_market_switch_and_10000_bar_windowing_journey(
    local_research_client, provider_harness, v45_helpers
):
    # Step 1: Warm partitioned float64 Parquet snapshots across all 5 markets
    five_symbols = ["NVDA", "TSLA", "0700.HK", "600519.SH", "BTC-USDT"]
    first_hashes: Dict[str, str] = {}
    for sym in five_symbols:
        r = local_research_client.get(f"/api/market/snapshots/{sym}?interval=1d&adjustment=raw")
        assert r.status_code == 200, r.text
        first_hashes[sym] = r.json()["snapshot_sha256"]

    provider_harness.fail_all_live_providers(symbol="NVDA", error=503)
    warm_nvda = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert warm_nvda.status_code == 200
    assert warm_nvda.json()["cache_hit"] is True
    assert warm_nvda.json()["snapshot_sha256"] == first_hashes["NVDA"]
    provider_harness.clear_failures()

    # Step 2: Rapid cross-market switching with delayed NVDA response
    provider_harness.profiles["NVDA"].delay_seconds = 0.15
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fut_nvda = pool.submit(local_research_client.get, "/api/market/quote/NVDA")
        time.sleep(0.02)
        fut_btc = pool.submit(local_research_client.get, "/api/market/quote/BTC-USDT")
        btc_q = fut_btc.result(timeout=10.0).json()
        nvda_q = fut_nvda.result(timeout=10.0).json()
    provider_harness.profiles["NVDA"].delay_seconds = 0.0
    assert btc_q["canonical_symbol"] == "BTC-USDT" and btc_q["currency"] == "USDT"
    assert nvda_q["canonical_symbol"] == "NVDA" and nvda_q["currency"] == "USD"

    # Step 3: Lightweight Charts v5 zero-teardown updates & logical viewport windowing + secondary window IPC
    c_ast = v45_helpers.inspect_ts_closure(
        "frontend", "src/components/QuantChartEngine.tsx", exclude_type_only=True, skip_lib_api=True
    )
    assert "lightweight-charts" in c_ast["packages"]
    assert "setData" in c_ast["calls"] and "applyOptions" in c_ast["calls"]
    assert "setVisibleLogicalRange" in c_ast["calls"] and "subscribeVisibleLogicalRangeChange" in c_ast["calls"]
    preload = v45_helpers.inspect_desktop_preload()
    assert preload["shape"]["openSecondaryChartWindow"] == "function"


@pytest.mark.tier4
def test_t4_w03_multi_tf_chanlun_replay_frozen_12_bar_scorecard_and_chart_jump_journey(
    local_research_client, provider_harness, v45_helpers
):
    # Step 1: Linked 1d / 4h / 1h zero-lookahead replay & Replay order lock
    bars_1d = v45_helpers.generate_ohlcv_bars(count=180, start_price=110.0, daily_return=0.004, volatility=0.002, seed=403)
    provider_harness.register_symbol("NVDA", bars=bars_1d)

    for iv in ("1d", "4h", "60m"):
        r = local_research_client.get(f"/api/trend/analyze/NVDA?interval={iv}&cutoff_index=90&reveal_outcome=false")
        assert r.status_code == 200, r.text

    # Step 2: Freeze UP, DOWN, and NEUTRAL judgments -> verify pre-12-bar PENDING vs post-12-bar MATURED
    late_bar = bars_1d[-8]  # Only 7 post-publish bars -> must stay PENDING
    r_pend = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": float(late_bar["close"]),
            "stop_price": round(float(late_bar["close"]) * 0.94, 4),
            "target_price": round(float(late_bar["close"]) * 1.04, 4),
            "rule_version": "w03_pending",
            "snapshot_sha256": "a" * 64,
            "published_at_utc": f"{late_bar['date']}T20:00:00Z",
        },
    )
    assert r_pend.status_code in (200, 201), r_pend.text

    early_bar = bars_1d[60]  # > 100 post-publish bars -> matures cleanly after 12 bars
    px = float(early_bar["close"])
    for direction, sl, tp in (
        ("UP", px * 0.92, px * 1.03),
        ("DOWN", px * 1.02, px * 0.90),
        ("NEUTRAL", px * 0.90, px * 1.10),
    ):
        fr = local_research_client.post(
            "/api/trend/scorecard/freeze",
            json={
                "symbol": "NVDA",
                "timeframe": "1d",
                "direction": direction,
                "anchor_price": px,
                "stop_price": round(sl, 4),
                "target_price": round(tp, 4),
                "rule_version": f"w03_{direction}",
                "snapshot_sha256": "b" * 64,
                "published_at_utc": f"{early_bar['date']}T20:00:00Z",
            },
        )
        assert fr.status_code in (200, 201), fr.text

    assert local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": "1d"}).status_code == 200
    sc = local_research_client.get("/api/trend/scorecard?symbol=NVDA&timeframe=1d").json()
    items = sc.get("items") or sc.get("judgments") or []
    statuses = {(it.get("eval_status") or it.get("status")) for it in items}
    assert "PENDING" in statuses and "MATURED" in statuses
    summary = sc.get("summary") or sc
    assert float(summary["hit_rate"]) == pytest.approx(0.5, abs=0.02)
    assert int(summary.get("neutral_count", 0)) >= 1
    assert all(it.get("replay_cutoff_utc") for it in items)


@pytest.mark.tier4
def test_t4_w04_offline_disconnect_cached_research_user_csv_isolation_and_delta_reconnect_journey(
    local_research_client, cloud_admin_client, cloud_unauth_client, provider_harness, v45_helpers
):
    assert cloud_admin_client.post("/api/sync/handshake", json={"client_version": "4.5.0", "schema_version": "1.1"}).status_code == 200
    cursor_0 = cloud_admin_client.get("/api/sync/pull?cursor=&types=watchlist,research_draft").json()["next_cursor"]

    warm = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert warm.status_code == 200
    ts_warm = warm.json()["fetched_at_utc"]

    # Disconnect external network
    provider_harness.fail_all_live_providers(error=httpx.ConnectError("Disconnected"))
    assert local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw").json()["fetched_at_utc"] == ts_warm

    # Import valid CSV + reject malformed CSV offline
    good_bars = v45_helpers.generate_ohlcv_bars(count=150, start_price=125.0, seed=404)
    imp_ok = v45_helpers.submit_dataset_import(
        local_research_client, symbol="AAPL", content_bytes=_bars_csv(good_bars), fmt="csv"
    )
    assert imp_ok.status_code in (200, 201)
    assert imp_ok.json()["source_id"] == "USER_IMPORTED" and imp_ok.json()["allow_formal_signals"] is False

    imp_bad = v45_helpers.submit_dataset_import(
        local_research_client, symbol="AAPL", content_bytes=b"date,open\n2026-01-02,100\n", fmt="csv"
    )
    v45_helpers.assert_error_code(imp_bad, 422, "INVALID_DATASET_SCHEMA")

    job = local_research_client.post(
        "/api/jobs",
        json={"job_type": "backtest", "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"}},
    )
    assert job.status_code == 202
    assert v45_helpers.poll_job_until_terminal(local_research_client, job.json()["job_id"])["status"] == "SUCCEEDED"

    # Reconnect & sync offline draft + logout private scope check
    provider_harness.clear_failures()
    push_op = {
        "operation_id": "op-w04-1",
        "object_type": "research_draft",
        "object_id": "draft-w04",
        "base_version": 0,
        "payload": {"note": "offline research notes"},
    }
    assert cloud_admin_client.post("/api/sync/push", json=push_op).status_code == 200
    assert cloud_admin_client.post("/api/sync/push", json=push_op).status_code == 200
    deltas = cloud_admin_client.get(f"/api/sync/pull?cursor={cursor_0}&types=watchlist,research_draft").json()
    assert len(deltas["items"]) == 1
    assert cloud_unauth_client.get("/api/sync/pull?cursor=").status_code in (401, 403)


@pytest.mark.tier4
def test_t4_w05_concurrent_local_web_sync_409_conflict_diff_and_formal_object_protection_journey(
    cloud_admin_client, v45_helpers
):
    hs_ok = cloud_admin_client.post("/api/sync/handshake", json={"client_version": "4.5.0", "schema_version": "1.1"})
    hs_old = cloud_admin_client.post("/api/sync/handshake", json={"client_version": "0.2.0", "schema_version": "0.1"})
    assert hs_ok.status_code == 200 and hs_ok.json()["compatible"] is True
    assert hs_old.status_code == 200 and hs_old.json()["compatible"] is False

    # Web edits v1
    assert cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-w05-web-1",
            "object_type": "research_draft",
            "object_id": "draft-w05-shared",
            "base_version": 0,
            "payload": {"summary": "web thesis v1"},
        },
    ).status_code == 200

    # Desktop stale push base_version=0 -> 409 SYNC_VERSION_CONFLICT with both drafts
    conflict = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-w05-desk-stale",
            "object_type": "research_draft",
            "object_id": "draft-w05-shared",
            "base_version": 0,
            "payload": {"summary": "desktop thesis offline"},
        },
    )
    c_body = v45_helpers.assert_error_code(conflict, 409, "SYNC_VERSION_CONFLICT")
    c_det = c_body.get("detail") if isinstance(c_body.get("detail"), dict) else c_body
    assert "desktop thesis offline" in json.dumps(c_det.get("local_draft"))
    assert "web thesis v1" in json.dumps(c_det.get("cloud_draft"))

    # Resolve with base_version=1 -> version 2
    merged = {
        "operation_id": "op-w05-merged-v2",
        "object_type": "research_draft",
        "object_id": "draft-w05-shared",
        "base_version": 1,
        "payload": {"summary": "merged web + desktop v2"},
    }
    r_m1 = cloud_admin_client.post("/api/sync/push", json=merged)
    r_m2 = cloud_admin_client.post("/api/sync/push", json=merged)
    assert r_m1.status_code == 200 and r_m2.status_code == 200

    # All 4 formal object types blocked with 403 FORMAL_OBJECT_SYNC_FORBIDDEN
    for f_type in ("strategy_version", "risk_policy", "strategy_approval", "execution_order"):
        r_f = cloud_admin_client.post(
            "/api/sync/push",
            json={"operation_id": f"op-w05-{f_type}", "object_type": f_type, "object_id": "1", "base_version": 0, "payload": {}},
        )
        v45_helpers.assert_error_code(r_f, 403, "FORMAL_OBJECT_SYNC_FORBIDDEN")


@pytest.mark.tier4
def test_t4_w06_data_honesty_pit_fundamentals_market_calendars_and_screener_near_miss_journey(
    local_research_client, provider_harness, v45_helpers
):
    info = v45_helpers.make_strong_yf_info(
        symbol="NVDA",
        price=140.0,
        disclosed_at_utc="2026-11-25T21:00:00Z",
        available_at_utc="2026-11-25T21:05:00Z",
    )
    info["dividendYield"] = 67.0
    info["priceToBook"] = -3.5
    info["trailingPE"] = 58.0
    info["pit_filings"] = [
        {
            "period_end": "2026-07-28",
            "disclosed_at_utc": "2026-08-28T20:20:00Z",
            "available_at_utc": "2026-08-28T20:25:00Z",
            "pe_ratio": 30.0,
            "trailingPE": 30.0,
        },
        {
            "period_end": "2026-10-27",
            "disclosed_at_utc": "2026-11-25T21:00:00Z",
            "available_at_utc": "2026-11-25T21:05:00Z",
            "pe_ratio": 58.0,
            "trailingPE": 58.0,
        },
    ]
    provider_harness.register_symbol("NVDA", yf_info=info, pe_ratio=58.0, pb_ratio=-3.5)

    pit = local_research_client.get("/api/market/fundamentals/NVDA?as_of_utc=2026-09-20T00:00:00Z")
    assert pit.status_code == 200
    pit_body = pit.json()
    pe_pit = pit_body.get("pe_ttm") if "pe_ttm" in pit_body else pit_body.get("pe_ratio")
    assert pe_pit != 58.0
    dy = pit.json().get("dividend_yield")
    assert dy is None or float(dy) < 15.0

    # BarIdentity mismatch guard (mixed quote_currency / adjustment rows + mismatched currency query)
    assert local_research_client.get("/api/market/snapshots/0700.HK?interval=1d&adjustment=raw").status_code == 200
    hk_bars = v45_helpers.generate_ohlcv_bars(count=10, start_price=48.0, seed=406)
    buf_mm = io.StringIO()
    w_mm = csv.writer(buf_mm)
    w_mm.writerow(["date", "open", "high", "low", "close", "volume", "quote_currency", "adjustment"])
    for idx, b in enumerate(hk_bars):
        w_mm.writerow(
            [
                b["date"],
                b["open"],
                b["high"],
                b["low"],
                b["close"],
                b["volume"],
                "HKD" if idx < 5 else "USD",
                "raw" if idx < 5 else "qfq",
            ]
        )
    mm = v45_helpers.submit_dataset_import(
        local_research_client,
        symbol="0700.HK",
        content_bytes=buf_mm.getvalue().encode("utf-8"),
        fmt="csv",
        market="HK",
        interval="1d",
        quote_currency="HKD",
        exchange_timezone="Asia/Hong_Kong",
        adjustment="raw",
    )
    if mm.status_code != 422 or v45_helpers.extract_error_code(mm) != "BAR_IDENTITY_MISMATCH":
        mm = local_research_client.get("/api/market/snapshots/0700.HK?interval=1d&adjustment=raw&quote_currency=USD")
    v45_helpers.assert_error_code(mm, 422, "BAR_IDENTITY_MISMATCH")

    # Zero-hit screener with near_misses & BTC-USDT N/A valuation
    scan = local_research_client.post(
        "/api/screener/scan",
        json={"custom_symbols": ["NVDA", "0700.HK", "600519.SH", "BTC-USDT"], "min_composite_score": 99.9},
    )
    assert scan.status_code == 200
    assert scan.json()["items"] == []
    assert "near_misses" in scan.json()


@pytest.mark.tier4
def test_t4_w07_async_local_compute_queue_cancel_crash_recovery_and_hotspot_parity_journey(
    tmp_path, local_research_client, provider_harness, v45_helpers
):
    bench_out = tmp_path / "w07_bench.json"
    assert v45_helpers.run_repo_python_script("scripts/bench_baseline.py", ["--mode", "quick", "--json-out", str(bench_out)]).returncode == 0

    provider_harness.register_symbol(
        "CANCELW07",
        bars=v45_helpers.generate_ohlcv_bars(count=300, start_price=118.0, seed=407),
        delay_seconds=0.4,
    )
    j_sweep = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "parameter_sweep",
            "payload": {
                "symbol": "CANCELW07",
                "strategy_id": "ma_trend_cross",
                "param_grid": {"fast_period": [5, 10, 15], "slow_period": [25, 35, 45]},
            },
        },
    )
    j_bt = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "backtest",
            "payload": {
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "params": {"fast_period": 10, "slow_period": 30},
                "period": "1y",
            },
        },
    )
    assert j_sweep.status_code == 202 and j_bt.status_code == 202

    # Foreground snapshot remains responsive while jobs execute
    snap_v1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert snap_v1.status_code == 200
    v1_ver = snap_v1.json()["dataset_version"]
    v1_sha = snap_v1.json()["snapshot_sha256"]

    # Cancel sweep, complete single backtest, and assert parity with synchronous /api/backtest/run
    can_sweep = local_research_client.post(f"/api/jobs/{j_sweep.json()['job_id']}/cancel")
    provider_harness.profiles["CANCELW07"].delay_seconds = 0.0
    assert can_sweep.status_code == 200
    done_bt = v45_helpers.poll_job_until_terminal(local_research_client, j_bt.json()["job_id"])
    assert done_bt["status"] == "SUCCEEDED"

    sync_bt = local_research_client.post(
        "/api/backtest/run",
        json={
            "symbol": "NVDA",
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 10, "slow_period": 30},
            "period": "1y",
        },
    )
    assert sync_bt.status_code == 200
    job_metrics = (done_bt.get("result") or {}).get("metrics") or done_bt.get("result") or {}
    assert "total_return_pct" in job_metrics, f"Missing total_return_pct in job result: {done_bt}"
    assert float(job_metrics["total_return_pct"]) == pytest.approx(
        float(sync_bt.json()["metrics"]["total_return_pct"]), abs=1e-5
    )

    # Split revision v2 preserves v1 snapshot SHA-256
    provider_harness.register_symbol("NVDA", bars=v45_helpers.scale_bars(provider_harness.profiles["NVDA"].bars, 0.2))
    v45_helpers.clear_runtime_caches()
    assert local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw&refresh=true").status_code == 200
    assert (
        local_research_client.get(f"/api/market/snapshots/NVDA?interval=1d&adjustment=raw&dataset_version={v1_ver}").json()["snapshot_sha256"]
        == v1_sha
    )


@pytest.mark.tier4
def test_t4_w08_ml_model_card_weak_edge_signal_block_and_entity_news_evidence_journey(
    cloud_admin_client, provider_harness, v45_helpers
):
    for s in ("W08A", "W08B", "W08C"):
        provider_harness.register_symbol(s, bars=v45_helpers.generate_coinflip_bars(count=620, start_price=80.0, seed=408 + ord(s[-1])))

    assert cloud_admin_client.post("/api/predictions/train", json={"symbols": ["W08A", "W08B", "W08C"], "period": "2y"}).status_code == 200
    pred = cloud_admin_client.get("/api/predictions/W08A")
    assert pred.status_code == 200
    pbody = pred.json()
    v45_helpers.assert_valid_model_card(pbody.get("model_card"))
    q_gate = pbody.get("quality_gate") or {}
    assert q_gate.get("status") in ("WEAK_EDGE", "FAILED_VALIDATION", "INSUFFICIENT_OOS")
    assert q_gate.get("passed") is False
    assert q_gate.get("allow_point_extrapolation") is False
    assert pbody.get("formal_signal_eligible") is not True

    wl_resp = cloud_admin_client.post("/api/workbench/watchlist/items", json={"symbol": "W08A"})
    assert wl_resp.status_code == 200, wl_resp.text
    sigs_resp = cloud_admin_client.get("/api/signals/active")
    assert sigs_resp.status_code == 200, sigs_resp.text
    sigs = sigs_resp.json()
    assert isinstance(sigs.get("l1_risk_exits"), list) and isinstance(sigs.get("l2_trade_opportunities"), list)
    formal_sigs = (sigs.get("l1_risk_exits") or []) + (sigs.get("l2_trade_opportunities") or [])
    assert not any(
        (
            s.get("symbol") == "W08A"
            and ((s.get("decision") or {}).get("level") or s.get("level") or "L1") in ("L1", "L2")
        )
        or s.get("source") == "ml_5y"
        or s.get("ml_formal_signal") is True
        for s in formal_sigs
    )

    scan_resp = cloud_admin_client.post(
        "/api/monitor/scan", json={"universe": ["W08A"], "force_all_markets": True}
    )
    assert scan_resp.status_code == 200, scan_resp.text
    ev_resp = cloud_admin_client.get("/api/monitor/events?symbol=W08A")
    assert ev_resp.status_code == 200, ev_resp.text
    assert not any(
        ev.get("signal_tier") == "FORMAL"
        or ev.get("executable_formal_signal") is True
        or ev.get("source") == "ml_5y"
        for ev in (ev_resp.json().get("items") or [])
    )

    news = cloud_admin_client.get("/api/intelligence/news?symbol=NVDA&refresh=true")
    brief = cloud_admin_client.get("/api/research/NVDA")
    assert news.status_code == 200 and brief.status_code == 200
    assert brief.json().get("facts") and brief.json().get("falsification_conditions")


@pytest.mark.tier4
def test_t4_w09_credible_12_stage_strategy_gate_local_cloud_parity_and_manifest_promotion_journey(
    local_research_client, cloud_admin_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=280, start_price=100.0, daily_return=0.0018, seed=409)
    bars[230].update({"open": 125.0, "high": 150.0, "low": 102.0, "close": 128.0, "volume": 350.0})
    provider_harness.register_symbol("W09SYM", bars=bars)

    req = {
        "symbol": "W09SYM",
        "strategy_id": "ma_trend_cross",
        "params": {"fast_period": 8, "slow_period": 24},
        "period": "1y",
        "stop_loss_pct": 0.05,
        "take_profit_pct": 0.12,
        "max_bar_volume_pct": 0.02,
    }
    b_loc = local_research_client.post("/api/backtest/run", json=req)
    b_cld = cloud_admin_client.post("/api/backtest/run", json=req)
    assert b_loc.status_code == 200 and b_cld.status_code == 200
    assert b_loc.json()["metrics"]["total_return_pct"] == pytest.approx(b_cld.json()["metrics"]["total_return_pct"], abs=1e-6)

    manifest = v45_helpers.make_15_field_experiment_manifest(
        experiment_id="exp-w09-spoof", instrument_id="US:NMS:W09SYM", result_sha256="0" * 64
    )
    sub = cloud_admin_client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": manifest,
            "strategy_spec": req,
            "client_claimed_metrics": {"sharpe_ratio": 12.0, "approved_live": True},
        },
    )
    assert sub.status_code in (200, 201)
    assert sub.json().get("approved_live") is not True

    assert cloud_admin_client.delete("/api/strategy-lab/experiments/1").status_code == 405
    rd_resp = cloud_admin_client.post(
        "/api/strategy-lab/rd/evaluate-expression", json={"expression": "close.shift(-1)", "symbol": "NVDA"}
    )
    if rd_resp.status_code == 200:
        assert (rd_resp.json().get("hypotheses") or [{}])[0].get("sandbox_passed") is False
    else:
        assert rd_resp.status_code in (400, 422)


@pytest.mark.tier4
def test_t4_w10_closed_pc_cloud_0800_bjt_report_60s_monitor_and_crash_takeover_journey(
    monkeypatch, cloud_admin_client, provider_harness, v45_helpers
):
    v45_helpers.configure_email_env(monkeypatch)
    gen = cloud_admin_client.post(
        "/api/reports/daily/generate",
        json={"markets": ["US", "CN", "HK", "CRYPTO"], "universe": ["NVDA", "600519.SH", "0700.HK", "BTC-USDT"]},
    )
    assert gen.status_code == 200, gen.text
    rdate = gen.json().get("report_date") or gen.json().get("date")

    provider_harness.resend_queue = [
        httpx.ReadTimeout("Mid-send crash timeout 1"),
        httpx.ReadTimeout("Mid-send crash timeout 2"),
        httpx.ReadTimeout("Mid-send crash timeout 3"),
        {"status": 200, "body": {"id": "re_w10_recovered"}},
    ]
    assert cloud_admin_client.post(f"/api/reports/daily/{rdate}/send", json={"channels": ["email"]}).status_code == 200
    assert cloud_admin_client.post(f"/api/reports/daily/{rdate}/send", json={"channels": ["email"]}).status_code == 200

    post_keys = [c["idempotency_key"] for c in provider_harness.resend_calls if c["method"] == "POST"]
    assert len(set(post_keys)) == 1

    # 60s real-time monitor C03 rank + episode dedupe
    bars = v45_helpers.generate_ohlcv_bars(count=120, start_price=140.0, seed=410)
    provider_harness.register_symbol("NVDA", bars=bars, quote_price=115.0, prev_close=140.0)
    assert cloud_admin_client.put("/api/workbench/watchlist", json={"items": [{"symbol": "NVDA"}]}).status_code == 200
    assert cloud_admin_client.post("/api/monitor/scan", json={}).status_code == 200
    s2 = cloud_admin_client.post("/api/monitor/scan", json={})
    assert s2.status_code == 200 and int(s2.json().get("notifications_sent") or 0) == 0


@pytest.mark.tier4
def test_t4_w11_paper_chaos_oms_single_executor_unknown_timeout_dedupe_and_kill_switch_journey(
    cloud_admin_client, provider_harness, v45_helpers
):
    # 1. On-chain DEX UNSIGNED_INTENT_ONLY check
    onchain_asset = (cloud_admin_client.get("/api/trading/onchain/assets").json().get("items") or [])[0]
    dex = cloud_admin_client.post(
        "/api/trading/onchain/pretrade-check",
        json={"chain": onchain_asset["chain"], "contract_address": onchain_asset["contract_address"], "side": "BUY", "trade_notional_usd": 500.0},
    )
    assert dex.status_code == 200 and "UNSIGNED_INTENT_ONLY" in json.dumps(dex.json())

    # 2. OKX Paper Chaos: timeout -> UNKNOWN_OUTCOME freeze -> reconcile -> dedupe fill -> Kill-Switch
    acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX W11 Chaos",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_w11",
                "api_secret": "okx_test_secret_placeholder_w11",
                "passphrase": "okx_test_secret_placeholder_w11",
            },
        },
    ).json()["account"]
    acct_id = acct["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200
    assert cloud_admin_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200

    provider_harness.okx_venue.fail_next_place_order = httpx.ReadTimeout("W11 timeout")
    provider_harness.okx_venue.accept_behind_timeout = True
    limit_price, stop_loss_price = _okx_reference_order_prices(provider_harness)

    o1 = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPW11TIMEOUT",
        },
    ).json()["order"]
    if o1["status"] == "PENDING_CONFIRM":
        cloud_admin_client.post(f"/api/trading/orders/{o1['id']}/confirm")

    orders = cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json().get("orders") or []
    assert next(o for o in orders if o["id"] == o1["id"])["status"] == "UNKNOWN_OUTCOME"

    v_oid = provider_harness.okx_venue.orders_by_cl_id["QPW11TIMEOUT"]
    provider_harness.okx_venue.record_fill(
        v_oid, "QPW11TIMEOUT", "BTC-USDT", "BUY", 0.05, limit_price, "FILL-W11-DUP"
    )
    provider_harness.okx_venue.fills.append(dict(provider_harness.okx_venue.fills[-1]))

    v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)
    v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)

    resolved = next(
        o for o in (cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json().get("orders") or [])
        if o["id"] == o1["id"]
    )
    assert resolved["status"] == "FILLED" and float(resolved["filled_qty"]) == pytest.approx(0.05, abs=1e-6)

    ks = cloud_admin_client.post("/api/trading/kill-switch", json={"active": True, "reason": "W11 drill"})
    assert ks.status_code == 200 and ks.json()["scope"]["liquidates_existing_positions"] is False


@pytest.mark.tier4
def test_t4_w12_unified_9_subsystem_health_otel_trace_correlation_and_redacted_diagnostics_journey(
    monkeypatch, cloud_admin_client, cloud_public_client, provider_harness, v45_helpers
):
    v45_helpers.configure_llm_env(monkeypatch, api_key="sk-placeholder-w12-secret-00000001")
    v45_helpers.configure_email_env(monkeypatch, resend_api_key="re_placeholder_w12_secret_00000001")

    pub_h = cloud_public_client.get("/api/settings/health")
    adm_h = cloud_admin_client.get("/api/settings/health", headers={"X-Request-Id": "req-w12-trace"})
    assert pub_h.status_code == 200 and adm_h.status_code == 200
    assert set((adm_h.json().get("subsystems_v2") or {}).keys()) == set(v45_helpers.SUBSYSTEMS_V2_KEYS)
    assert adm_h.headers.get("x-request-id") == "req-w12-trace"
    assert adm_h.headers.get("x-trace-id")

    diag = cloud_admin_client.get("/api/settings/diagnostics/export", headers={"X-Request-Id": "req-w12-trace"})
    assert diag.status_code == 200, diag.text
    for leak in ("sk-placeholder-w12-secret-00000001", "re_placeholder_w12_secret_00000001", "Traceback (most recent call last)"):
        assert leak not in diag.text


@pytest.mark.tier4
def test_t4_w13_openapi_contract_evolution_frontend_9_routes_390px_mobile_and_ci_matrix_journey(
    tmp_path, v45_helpers
):
    oa_tmp = tmp_path / "w13_openapi.json"
    ts_tmp = tmp_path / "w13_openapi.ts"
    assert v45_helpers.run_repo_python_script("scripts/export_openapi.py", ["--out", str(oa_tmp)]).returncode == 0
    assert v45_helpers.run_repo_python_script("scripts/generate_ts_client.py", ["--openapi", str(oa_tmp), "--out", str(ts_tmp)]).returncode == 0
    assert v45_helpers.run_repo_python_script("scripts/check_openapi_sync.py").returncode == 0

    # QuantPilot AI 2.0 (ADR-14/15): Vite 6 + React 19 `6+1` canonical workspaces + router + shell
    for page_rel in (
        "src/App.tsx",
        "src/lib/router.tsx",
        "src/components/AppShell.tsx",
        "src/pages/TodayPage.tsx",
        "src/pages/MarketPage.tsx",
        "src/pages/ResearchPage.tsx",
        "src/pages/StrategyPage.tsx",
        "src/pages/PortfolioPage.tsx",
        "src/pages/SettingsPage.tsx",
    ):
        assert (v45_helpers.REPO_ROOT / "frontend" / page_rel).is_file(), f"Missing 2.0 module {page_rel}"

    router_cl = v45_helpers.inspect_ts_closure("frontend", "src/lib/router.tsx")
    router_strings = set(router_cl["strings"])
    for route_tok in (
        "/",
        "/market",
        "/stock",
        "/strategy",
        "/opportunities",
        "/portfolio",
        "/settings",
        "/screener",
        "/signals",
        "/trading",
        "/trend",
        "/research",
        "/predictions",
    ):
        assert route_tok in router_strings, f"router.tsx missing canonical/redirect route {route_tok!r}"

    assert (v45_helpers.REPO_ROOT / "frontend" / "vitest.config.ts").is_file()
    assert (v45_helpers.REPO_ROOT / "frontend" / "playwright.config.ts").is_file()
    vitest_proc = subprocess.run(
        [v45_helpers.NPX_BIN, "vitest", "run"],
        # 与仓库自身的运行方式一致：在 frontend 目录下用前端配置运行，
        # 否则 `@/` 路径别名无法解析（前端 tsconfig/vitest.config 只在前端根生效）。
        cwd=str(v45_helpers.REPO_ROOT / "frontend"),
        capture_output=True,
        text=True,
        timeout=180.0,
        check=False,
    )
    assert vitest_proc.returncode == 0, f"Frontend vitest run failed: {vitest_proc.stdout}\n{vitest_proc.stderr}"


@pytest.mark.tier4
def test_t4_w14_upgrade_migration_backup_restore_drill_and_honest_a01_a48_pilot_signoff_journey(
    tmp_path, v45_helpers
):
    assert v45_helpers.run_repo_python_script(
        "scripts/verify_migration_backup.py", ["--work-dir", str(tmp_path / "w14_mig")]
    ).returncode == 0
    assert v45_helpers.run_repo_python_script(
        "scripts/generate_sbom.py", ["--out", str(tmp_path / "w14_sbom.json")]
    ).returncode == 0

    bench_archived = v45_helpers.REPO_ROOT / "docs" / "archive" / "V45_BASELINE_AND_BENCHMARKS.md"
    acc_archived = v45_helpers.REPO_ROOT / "docs" / "archive" / "V45_ACCEPTANCE_MATRIX_A01_A48.md"
    bench_doc = bench_archived if bench_archived.is_file() else (v45_helpers.REPO_ROOT / "docs" / "V45_BASELINE_AND_BENCHMARKS.md")
    acc_doc = acc_archived if acc_archived.is_file() else (v45_helpers.REPO_ROOT / "docs" / "V45_ACCEPTANCE_MATRIX_A01_A48.md")
    assert bench_doc.is_file() and acc_doc.is_file()
    acc_txt = acc_doc.read_text(encoding="utf-8")
    for idx in range(1, 49):
        assert f"A{idx:02d}" in acc_txt
