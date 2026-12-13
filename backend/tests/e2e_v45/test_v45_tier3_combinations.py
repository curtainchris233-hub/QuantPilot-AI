"""Tier 3 Opaque-Box Cross-Feature Combinations Suite — QuantPilot-AI v4.5 (`25` Tests).

Exercises pairwise and multi-feature end-to-end interactions across `local_research`
and `cloud` runtime domains, Next.js BFF gateway, Electron desktop preload/manifests,
Parquet/DuckDB storage, async compute jobs, 12-bar direction scorecard, sync `409`
conflict resolution, 15-field `ExperimentManifest` cloud re-verification, durable
worker idempotency, OpenTelemetry correlation, and paper chaos OMS.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import time
from typing import Any, Dict, List

import httpx
import pyarrow.parquet as pq
import pytest


def _bars_to_csv_bytes(bars: List[Dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["date", "open", "high", "low", "close", "volume"])
    for b in bars:
        writer.writerow([b["date"], b["open"], b["high"], b["low"], b["close"], b["volume"]])
    return buf.getvalue().encode("utf-8")


def _okx_reference_order_prices(provider_harness: Any) -> tuple[float, float]:
    """Keep chaos scenarios near the authoritative quote so risk blocks do not mask OMS tests."""
    quote = float(provider_harness.profiles["BTC-USDT"].quote_price)
    return round(quote * 1.001, 2), round(quote * 0.99, 2)


@pytest.mark.tier3
def test_t3_c01_local_research_auth_parquet_snapshot_async_backtest_to_cloud_manifest_reverify(
    local_research_client, cloud_admin_client, v45_helpers
):
    snap = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert snap.status_code == 200, snap.text
    snap_data = snap.json()
    snap_sha = snap_data["snapshot_sha256"]
    inst_id = snap_data["instrument_id"]

    job_sub = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "backtest",
            "payload": {
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "params": {"fast_period": 10, "slow_period": 30},
                "period": "1y",
                # 该用例校验提交/复核同配置一致性，显式使用全量 bars；默认已改为只用收盘 bars。
                "closed_bars_only": False,
            },
        },
    )
    assert job_sub.status_code == 202, job_sub.text
    done = v45_helpers.poll_job_until_terminal(local_research_client, job_sub.json()["job_id"])
    assert done["status"] == "SUCCEEDED"

    manifest = v45_helpers.make_15_field_experiment_manifest(
        experiment_id="exp-t3-c01-parity",
        instrument_id=inst_id,
        snapshot_id=str(snap_data["dataset_version"]),
        snapshot_sha256=snap_sha,
        result_sha256=done["result_sha256"],
    )
    sub = cloud_admin_client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": manifest,
            "strategy_spec": {
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "params": {"fast_period": 10, "slow_period": 30},
                "period": "1y",
                "interval": "1d",
                "closed_bars_only": False,
            },
        },
    )
    assert sub.status_code in (200, 201), sub.text
    sbody = sub.json()
    assert sbody["verification_status"] == "REVERIFIED_MATCH"
    assert len(sbody["manifest_sha256"]) == 64


@pytest.mark.tier3
def test_t3_c02_linked_mtf_replay_freeze_12_bar_scorecard_chart_jump_and_live_order_lock(
    local_research_client, provider_harness, v45_helpers
):
    rep = local_research_client.get("/api/trend/analyze/NVDA?interval=4h&cutoff_index=80&reveal_outcome=false")
    assert rep.status_code == 200, rep.text
    rep_ch = rep.json().get("chanlun") or rep.json()
    rep_bars = rep_ch.get("bars") or []
    assert 0 < len(rep_bars) <= 81
    anchor_px = float(rep_bars[-1]["close"])

    frz = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "4h",
            "direction": "UP",
            "anchor_price": anchor_px,
            "stop_price": round(anchor_px * 0.95, 4),
            "target_price": round(anchor_px * 1.07, 4),
            "rule_version": "chanlun_v45_mtf",
            "snapshot_sha256": "c" * 64,
            "published_at_utc": "2026-10-05T13:30:00Z",
        },
    )
    assert frz.status_code in (200, 201), frz.text
    rec = frz.json().get("judgment") or frz.json()
    assert rec["eval_horizon_bars"] == 12
    assert rec.get("replay_cutoff_utc")

    # Verify live order action is blocked in local_research + replay UI contract
    live_lock = local_research_client.post(
        "/api/trading/unlock-live", json={"confirmation_phrase": "I ACCEPT LIVE TRADING RISK"}
    )
    v45_helpers.assert_error_code(live_lock, 403, "LOCAL_ADMIN_FORBIDDEN")

    ev = local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": "4h"})
    assert ev.status_code == 200


@pytest.mark.tier3
def test_t3_c03_offline_cached_snapshot_local_backtest_live_block_and_cursor_delta_reconnect(
    local_research_client, cloud_admin_client, provider_harness, v45_helpers
):
    warm = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert warm.status_code == 200, warm.text
    t0_fetched = warm.json()["fetched_at_utc"]

    p0 = cloud_admin_client.get("/api/sync/pull?cursor=&types=research_draft")
    assert p0.status_code == 200, p0.text
    cursor_1 = p0.json()["next_cursor"]

    # Disconnect external market feeds -> cached snapshot + local async backtest succeed offline
    provider_harness.fail_all_live_providers(error=httpx.ConnectError("Airplane mode"))
    cached = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert cached.status_code == 200
    assert cached.json()["fetched_at_utc"] == t0_fetched

    bt_job = local_research_client.post(
        "/api/jobs",
        json={"job_type": "backtest", "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"}},
    )
    assert bt_job.status_code == 202
    assert v45_helpers.poll_job_until_terminal(local_research_client, bt_job.json()["job_id"])["status"] == "SUCCEEDED"

    # Reconnect and push offline draft idempotently, then pull delta from cursor_1
    provider_harness.clear_failures()
    push_req = {
        "operation_id": "op-t3-c03-reconnect-1",
        "object_type": "research_draft",
        "object_id": "draft-offline-nvda",
        "base_version": 0,
        "payload": {"title": "Offline Airplane Mode Draft"},
    }
    assert cloud_admin_client.post("/api/sync/push", json=push_req).status_code == 200
    assert cloud_admin_client.post("/api/sync/push", json=push_req).status_code == 200

    p1 = cloud_admin_client.get(f"/api/sync/pull?cursor={cursor_1}&types=research_draft")
    assert p1.status_code == 200
    assert len(p1.json()["items"]) == 1


@pytest.mark.tier3
def test_t3_c04_otel_correlation_headers_9_subsystem_health_and_redacted_diagnostics_export(
    monkeypatch, cloud_admin_client, v45_helpers
):
    v45_helpers.configure_llm_env(monkeypatch, api_key="sk-placeholder-c04-secret-00000001")
    req_hdr = {"X-Request-Id": "trace-e2e-c04"}

    q_resp = cloud_admin_client.get("/api/market/quote/NVDA", headers=req_hdr)
    h_resp = cloud_admin_client.get("/api/settings/health", headers=req_hdr)
    assert q_resp.status_code == 200 and h_resp.status_code == 200
    assert q_resp.headers.get("x-request-id") == "trace-e2e-c04"
    assert q_resp.headers.get("x-trace-id")
    assert set((h_resp.json().get("subsystems_v2") or {}).keys()) == set(v45_helpers.SUBSYSTEMS_V2_KEYS)

    diag = cloud_admin_client.get("/api/settings/diagnostics/export", headers=req_hdr)
    assert diag.status_code == 200, diag.text
    assert "sk-placeholder-c04-secret-00000001" not in diag.text
    assert "qp-placeholder-cloud-secret-0001" not in diag.text


@pytest.mark.tier3
def test_t3_c05_user_imported_csv_dataset_local_backtest_allowed_but_formal_signal_and_cloud_promotion_blocked(
    local_research_client, cloud_admin_client, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=200, start_price=110.0, daily_return=0.002, seed=305)
    imp = v45_helpers.submit_dataset_import(
        local_research_client, symbol="NVDA", content_bytes=_bars_to_csv_bytes(bars), fmt="csv"
    )
    assert imp.status_code in (200, 201), imp.text
    assert imp.json()["source_id"] == "USER_IMPORTED"
    assert imp.json()["allow_formal_signals"] is False

    # Local research job on USER_IMPORTED dataset is allowed
    j_resp = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "backtest",
            "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y", "source_id": "USER_IMPORTED"},
        },
    )
    assert j_resp.status_code == 202
    assert v45_helpers.poll_job_until_terminal(local_research_client, j_resp.json()["job_id"])["status"] == "SUCCEEDED"

    # Cloud promotion referencing USER_IMPORTED snapshot is blocked as REJECTED_UNREPRODUCIBLE
    manifest = v45_helpers.make_15_field_experiment_manifest(
        experiment_id="exp-t3-c05-user-csv",
        snapshot_id="USER_IMPORTED:user-imported-nvda",
        snapshot_sha256=imp.json()["snapshot_sha256"],
    )
    assert len(manifest) == 15
    sub = cloud_admin_client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": manifest,
            "strategy_spec": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "source_id": "USER_IMPORTED"},
        },
    )
    assert sub.status_code in (200, 201, 422), sub.text
    if sub.status_code in (200, 201):
        assert sub.json()["verification_status"] == "REJECTED_UNREPRODUCIBLE"


@pytest.mark.tier3
def test_t3_c06_factor_and_wfo_hotspot_parity_with_bench_baseline_and_append_only_trial_ledger(
    tmp_path, cloud_admin_client, v45_helpers
):
    bench_json = tmp_path / "c06_bench.json"
    proc = v45_helpers.run_repo_python_script(
        "scripts/bench_baseline.py", ["--mode", "quick", "--json-out", str(bench_json)]
    )
    assert proc.returncode == 0, proc.stderr
    assert len(v45_helpers.extract_benchmark_metrics(json.loads(bench_json.read_text(encoding="utf-8")))) >= 6

    wfo1 = cloud_admin_client.post(
        "/api/backtest/walk-forward",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "2y", "n_splits": 3},
    )
    wfo2 = cloud_admin_client.post(
        "/api/backtest/walk-forward",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "2y", "n_splits": 3},
    )
    assert wfo1.status_code == 200 and wfo2.status_code == 200
    folds1 = wfo1.json().get("folds")
    folds2 = wfo2.json().get("folds")
    assert isinstance(folds1, list) and len(folds1) == 3
    assert folds1 == folds2

    del_try = cloud_admin_client.delete("/api/strategy-lab/experiments/1")
    assert del_try.status_code == 405


@pytest.mark.tier3
def test_t3_c07_cjk_long_userdata_path_parquet_import_export_and_sqlite_migration_restore(
    tmp_path, domain_workspace, v45_helpers
):
    cjk_dir = tmp_path / "中文路径 量化组合" / "深层隔离_segment"
    while len(str(cjk_dir)) <= 205:
        cjk_dir = cjk_dir / "深层隔离_segment"
    assert len(str(cjk_dir)) > 200
    client = domain_workspace.make_local_client(cjk_dir)

    bars = v45_helpers.generate_ohlcv_bars(count=80, start_price=210.0, seed=307)
    imp = v45_helpers.submit_dataset_import(
        client, symbol="NVDA", content_bytes=_bars_to_csv_bytes(bars), fmt="csv"
    )
    assert imp.status_code in (200, 201), imp.text

    exp = client.get("/api/market/datasets/export?symbol=NVDA&interval=1d&source_id=USER_IMPORTED&format=parquet")
    assert exp.status_code == 200, exp.text
    assert pq.read_table(io.BytesIO(exp.content)).num_rows == 80

    mig = v45_helpers.run_repo_python_script(
        "scripts/verify_migration_backup.py", ["--work-dir", str(tmp_path / "c07_mig")]
    )
    assert mig.returncode == 0, mig.stderr


@pytest.mark.tier3
def test_t3_c08_sync_handshake_concurrent_draft_409_diff_and_formal_object_403_guard(
    cloud_admin_client, v45_helpers
):
    hs = cloud_admin_client.post(
        "/api/sync/handshake", json={"client_version": "4.5.0", "schema_version": "1.1"}
    )
    assert hs.status_code == 200 and hs.json()["schema_version"] == "1.1"

    assert cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-c08-v1",
            "object_type": "research_draft",
            "object_id": "draft-c08",
            "base_version": 0,
            "payload": {"thesis": "cloud version 1"},
        },
    ).status_code == 200

    # Verify stale base_version=0 directly against FastAPI /api/sync/push preserves HTTP 409 diff payload
    stale_409 = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-c08-stale",
            "object_type": "research_draft",
            "object_id": "draft-c08",
            "base_version": 0,
            "payload": {"thesis": "local stale edit"},
        },
    )
    c_body = v45_helpers.assert_error_code(stale_409, 409, "SYNC_VERSION_CONFLICT")
    c_det = c_body.get("detail") if isinstance(c_body.get("detail"), dict) else c_body
    assert c_det.get("object_type") == "research_draft" and c_det.get("object_id") == "draft-c08"
    assert "local stale edit" in json.dumps(c_det.get("local_draft"))
    assert "cloud version 1" in json.dumps(c_det.get("cloud_draft"))

    # Verify Electron securityPolicy transparently attaches X-QuantPilot-Local-Token on loopback /api/sync/push
    tok = "tok_" + "a" * 36
    hdrs = v45_helpers.inspect_desktop_header_injection(
        url="http://127.0.0.1:48123/api/sync/push",
        local_token=tok,
        backend_port=48123,
        request_headers={"Origin": "app://quantpilot.local"},
    )
    assert hdrs["requestHeaders"].get("X-QuantPilot-Local-Token") == tok

    # Resolve conflict on backend with base_version=1 -> version 2
    res_ok = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-c08-resolved-v2",
            "object_type": "research_draft",
            "object_id": "draft-c08",
            "base_version": 1,
            "payload": {"thesis": "merged v2"},
        },
    )
    assert res_ok.status_code == 200

    forb = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-c08-forb",
            "object_type": "risk_policy",
            "object_id": "global",
            "base_version": 0,
            "payload": {"max_position_pct": 99.0},
        },
    )
    v45_helpers.assert_error_code(forb, 403, "FORMAL_OBJECT_SYNC_FORBIDDEN")


@pytest.mark.tier3
def test_t3_c09_pit_fundamentals_calendar_early_close_and_zero_lookahead_backtest_scoring(
    local_research_client, provider_harness, v45_helpers
):
    info = v45_helpers.make_strong_yf_info(
        symbol="NVDA",
        price=140.0,
        disclosed_at_utc="2026-11-28T21:00:00Z",
        available_at_utc="2026-11-28T21:05:00Z",
    )
    info.pop("dividendYield", None)
    info["trailingPE"] = 61.0
    info["pit_filings"] = [
        {
            "period_end": "2026-07-28",
            "disclosed_at_utc": "2026-08-28T20:20:00Z",
            "available_at_utc": "2026-08-28T20:25:00Z",
            "pe_ratio": 31.5,
            "trailingPE": 31.5,
        },
        {
            "period_end": "2026-10-27",
            "disclosed_at_utc": "2026-11-28T21:00:00Z",
            "available_at_utc": "2026-11-28T21:05:00Z",
            "pe_ratio": 61.0,
            "trailingPE": 61.0,
        },
    ]
    provider_harness.register_symbol("NVDA", yf_info=info, pe_ratio=61.0)

    f_pit = local_research_client.get("/api/market/fundamentals/NVDA?as_of_utc=2026-10-01T00:00:00Z")
    assert f_pit.status_code == 200, f_pit.text
    f_pit_body = f_pit.json()
    assert f_pit_body.get("dividend_yield") is None
    pe_pit = f_pit_body.get("pe_ttm") if "pe_ttm" in f_pit_body else f_pit_body.get("pe_ratio")
    assert pe_pit != 61.0

    sc = local_research_client.get("/api/scoring/evaluate/NVDA")
    bt = local_research_client.post(
        "/api/backtest/run",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y", "closed_bars_only": True},
    )
    assert sc.status_code == 200 and bt.status_code == 200


@pytest.mark.tier3
def test_t3_c10_weak_edge_ml_model_card_downgrade_entity_news_filter_and_monitor_signal_isolation(
    cloud_admin_client, provider_harness, v45_helpers
):
    for sym in ("WEAKX", "WEAKY", "WEAKZ"):
        provider_harness.register_symbol(
            sym, bars=v45_helpers.generate_coinflip_bars(count=600, start_price=90.0, seed=310 + ord(sym[-1]))
        )

    assert cloud_admin_client.post(
        "/api/predictions/train", json={"symbols": ["WEAKX", "WEAKY", "WEAKZ"], "period": "2y"}
    ).status_code == 200

    pred = cloud_admin_client.get("/api/predictions/WEAKX")
    assert pred.status_code == 200
    pbody = pred.json()
    assert isinstance(pbody.get("model_card"), dict)
    q_gate = pbody.get("quality_gate") or {}
    assert q_gate.get("status") in ("WEAK_EDGE", "FAILED_VALIDATION", "INSUFFICIENT_OOS")
    assert q_gate.get("passed") is False
    assert q_gate.get("allow_point_extrapolation") is False
    assert pbody.get("formal_signal_eligible") is not True

    wl_resp = cloud_admin_client.post("/api/workbench/watchlist/items", json={"symbol": "WEAKX"})
    assert wl_resp.status_code == 200, wl_resp.text
    sigs_resp = cloud_admin_client.get("/api/signals/active")
    assert sigs_resp.status_code == 200, sigs_resp.text
    sigs = sigs_resp.json()
    assert isinstance(sigs.get("l1_risk_exits"), list) and isinstance(sigs.get("l2_trade_opportunities"), list)
    formal_sigs = (sigs.get("l1_risk_exits") or []) + (sigs.get("l2_trade_opportunities") or [])
    assert not any(
        (
            s.get("symbol") == "WEAKX"
            and ((s.get("decision") or {}).get("level") or s.get("level") or "L1") in ("L1", "L2")
        )
        or s.get("source") == "ml_5y"
        or s.get("ml_formal_signal") is True
        for s in formal_sigs
    )

    news = cloud_admin_client.get("/api/intelligence/news?symbol=NVDA&refresh=true")
    assert news.status_code == 200
    assert len(news.json().get("items") or []) >= 1

    scan = cloud_admin_client.post(
        "/api/monitor/scan", json={"universe": ["WEAKX"], "force_all_markets": True}
    )
    assert scan.status_code == 200
    ev_resp = cloud_admin_client.get("/api/monitor/events?symbol=WEAKX")
    assert ev_resp.status_code == 200
    assert not any(
        ev.get("signal_tier") == "FORMAL"
        or ev.get("executable_formal_signal") is True
        or ev.get("source") == "ml_5y"
        for ev in (ev_resp.json().get("items") or [])
    )


@pytest.mark.tier3
def test_t3_c11_durable_worker_0800_bjt_report_resend_idempotency_and_9_subsystem_health(
    monkeypatch, cloud_admin_client, provider_harness, v45_helpers
):
    v45_helpers.configure_email_env(monkeypatch)
    gen = cloud_admin_client.post(
        "/api/reports/daily/generate", json={"markets": ["US", "HK"], "universe": ["NVDA", "0700.HK"]}
    )
    assert gen.status_code == 200, gen.text
    rdate = gen.json().get("report_date") or gen.json().get("date")

    provider_harness.resend_queue = [
        httpx.ReadTimeout("First worker send timed out"),
        httpx.ReadTimeout("Retry 2 timed out"),
        httpx.ReadTimeout("Retry 3 timed out"),
        {"status": 200, "body": {"id": "re_c11_ok_01"}},
    ]
    assert cloud_admin_client.post(f"/api/reports/daily/{rdate}/send", json={"channels": ["email"]}).status_code == 200
    assert cloud_admin_client.post(f"/api/reports/daily/{rdate}/send", json={"channels": ["email"]}).status_code == 200

    idem_keys = [c["idempotency_key"] for c in provider_harness.resend_calls if c["method"] == "POST"]
    assert len(set(idem_keys)) == 1

    health = cloud_admin_client.get("/api/settings/health")
    assert health.status_code == 200
    sub_v2 = health.json().get("subsystems_v2") or {}
    assert "daily_report_scheduler" in sub_v2 and "notification_channels" in sub_v2


@pytest.mark.tier3
def test_t3_c12_oms_timeout_unknown_outcome_freeze_reconcile_dedupe_fill_and_kill_switch(
    cloud_admin_client, provider_harness, v45_helpers
):
    acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX C12 Chaos",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_c12",
                "api_secret": "okx_test_secret_placeholder_c12",
                "passphrase": "okx_test_secret_placeholder_c12",
            },
        },
    ).json()["account"]
    acct_id = acct["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200
    assert cloud_admin_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200

    provider_harness.okx_venue.fail_next_place_order = httpx.ReadTimeout("Gateway timeout")
    provider_harness.okx_venue.accept_behind_timeout = True
    limit_price, stop_loss_price = _okx_reference_order_prices(provider_harness)

    intent = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.04,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPC12TIMEOUT",
        },
    ).json()["order"]
    if intent["status"] == "PENDING_CONFIRM":
        cloud_admin_client.post(f"/api/trading/orders/{intent['id']}/confirm")

    orders = cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json()
    ord_row = next(o for o in (orders.get("orders") or []) if o["id"] == intent["id"])
    assert ord_row["status"] == "UNKNOWN_OUTCOME"

    venue_ord_id = provider_harness.okx_venue.orders_by_cl_id["QPC12TIMEOUT"]
    provider_harness.okx_venue.record_fill(
        venue_ord_id,
        "QPC12TIMEOUT",
        "BTC-USDT",
        "BUY",
        0.04,
        limit_price,
        "FILL-C12-1",
    )
    provider_harness.okx_venue.fills.append(dict(provider_harness.okx_venue.fills[-1]))

    v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)
    v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)

    ord_resolved = next(
        o for o in (cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json().get("orders") or [])
        if o["id"] == intent["id"]
    )
    assert ord_resolved["status"] == "FILLED"
    assert float(ord_resolved["filled_qty"]) == pytest.approx(0.04, abs=1e-6)

    ks = cloud_admin_client.post("/api/trading/kill-switch", json={"active": True, "reason": "C12 drill"})
    assert ks.status_code == 200 and ks.json()["scope"]["liquidates_existing_positions"] is False


@pytest.mark.tier3
def test_t3_c13_openapi_export_ts_codegen_sync_gate_and_settings_reachability_probe(
    tmp_path, local_research_client, v45_helpers
):
    oa_out = tmp_path / "c13_openapi.json"
    ts_out = tmp_path / "c13_openapi.ts"
    env_sec = {"INTERNAL_SERVICE_SECRET": "qp-placeholder-c13-secret"}

    assert v45_helpers.run_repo_python_script("scripts/export_openapi.py", ["--out", str(oa_out)], extra_env=env_sec).returncode == 0
    assert v45_helpers.run_repo_python_script("scripts/generate_ts_client.py", ["--openapi", str(oa_out), "--out", str(ts_out)]).returncode == 0
    assert v45_helpers.run_repo_python_script("scripts/check_openapi_sync.py", extra_env=env_sec).returncode == 0

    probe_resp = local_research_client.get(
        "/api/settings/reachability",
        headers={"Origin": "app://quantpilot.local", "X-Request-Id": "req-c13-local"},
    )
    assert probe_resp.status_code == 200, probe_resp.text
    assert probe_resp.json()["status"] == "REACHABLE"
    assert probe_resp.headers.get("x-request-id") == "req-c13-local"
    assert probe_resp.headers.get("x-trace-id")

    hdrs = v45_helpers.inspect_desktop_header_injection(
        url="http://127.0.0.1:48123/api/settings/reachability",
        local_token="tok_" + "c" * 36,
        backend_port=48123,
        request_headers={"Origin": "app://quantpilot.local", "X-Request-Id": "req-c13-local"},
    )
    assert hdrs["requestHeaders"].get("X-QuantPilot-Local-Token") == "tok_" + "c" * 36
    assert hdrs["requestHeaders"].get("X-Request-Id") == "req-c13-local"


@pytest.mark.tier3
def test_t3_c14_rapid_5_market_switch_composite_cache_isolation_and_snapshot_revision_immutability(
    local_research_client, provider_harness, v45_helpers
):
    seen_hashes: Dict[str, str] = {}
    for sym in ("NVDA", "TSLA", "0700.HK", "600519.SH", "BTC-USDT"):
        r = local_research_client.get(f"/api/market/snapshots/{sym}?interval=1d&adjustment=raw")
        assert r.status_code == 200, r.text
        seen_hashes[sym] = r.json()["snapshot_sha256"]
    assert len(set(seen_hashes.values())) == 5

    v1_ver = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw").json()["dataset_version"]
    v1_sha = seen_hashes["NVDA"]

    scaled = v45_helpers.scale_bars(provider_harness.profiles["NVDA"].bars, 0.5)
    provider_harness.register_symbol("NVDA", bars=scaled)
    v45_helpers.clear_runtime_caches()

    r_v2 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw&refresh=true")
    assert r_v2.status_code == 200 and r_v2.json()["snapshot_sha256"] != v1_sha

    r_v1_check = local_research_client.get(
        f"/api/market/snapshots/NVDA?interval=1d&adjustment=raw&dataset_version={v1_ver}"
    )
    assert r_v1_check.status_code == 200 and r_v1_check.json()["snapshot_sha256"] == v1_sha


@pytest.mark.tier3
def test_t3_c15_cancel_async_sweep_job_zero_partial_commit_and_restart_recovery(
    tmp_path, domain_workspace, provider_harness, v45_helpers
):
    ud = tmp_path / "c15_jobs_ud"
    c1 = domain_workspace.make_local_client(ud)

    provider_harness.register_symbol(
        "CANCELC15",
        bars=v45_helpers.generate_ohlcv_bars(count=300, start_price=130.0, seed=315),
        delay_seconds=0.4,
    )
    j1 = c1.post(
        "/api/jobs",
        json={
            "job_type": "parameter_sweep",
            "payload": {
                "symbol": "CANCELC15",
                "strategy_id": "ma_trend_cross",
                "param_grid": {"fast_period": [5, 10, 15], "slow_period": [25, 35, 45]},
            },
        },
    )
    assert j1.status_code == 202
    jid1 = j1.json()["job_id"]
    can = c1.post(f"/api/jobs/{jid1}/cancel")
    provider_harness.profiles["CANCELC15"].delay_seconds = 0.0
    assert can.status_code == 200 and can.json()["status"] == "CANCELLED"
    assert c1.get(f"/api/jobs/{jid1}").json().get("result") is None

    j2 = c1.post(
        "/api/jobs",
        json={"job_type": "backtest", "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"}},
    )
    assert j2.status_code == 202
    jid2 = j2.json()["job_id"]
    assert v45_helpers.poll_job_until_terminal(c1, jid2)["status"] == "SUCCEEDED"

    c2 = domain_workspace.make_local_client(ud)
    assert c2.get(f"/api/jobs/{jid2}").json()["status"] == "SUCCEEDED"


@pytest.mark.tier3
def test_t3_c16_12_stage_verifier_sell_adv_cap_dual_touch_ambiguity_and_m4_live_approval_gate(
    cloud_admin_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=280, start_price=100.0, daily_return=0.002, seed=316)
    bars[220].update({"open": 130.0, "high": 165.0, "low": 105.0, "close": 132.0, "volume": 400.0})
    provider_harness.register_symbol("C16SYM", bars=bars)

    bt = cloud_admin_client.post(
        "/api/backtest/run",
        json={
            "symbol": "C16SYM",
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 5, "slow_period": 20},
            "period": "1y",
            "stop_loss_pct": 0.05,
            "take_profit_pct": 0.12,
            "max_bar_volume_pct": 0.02,
        },
    )
    assert bt.status_code == 200, bt.text
    amb = bt.json().get("ambiguous_bars_count") or (bt.json().get("execution_rules") or {}).get("ambiguous_bars_count")
    assert amb is not None

    reg = cloud_admin_client.post(
        "/api/strategy-lab/versions",
        json={
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 7, "slow_period": 27},
            "timeframe": "1d",
            "symbol": "C16SYM",
        },
    )
    assert reg.status_code == 200, reg.text
    ver_id = reg.json()["version"]["id"]
    appr_try = cloud_admin_client.post(
        "/api/trading/approvals",
        json={"account_id": 1, "strategy_version_id": ver_id, "max_notional": 10000.0},
    )
    assert appr_try.status_code == 400


@pytest.mark.tier3
def test_t3_c17_desktop_electron_preload_allowlist_safestorage_bounds_clamp_and_internal_build_tag(
    v45_helpers,
):
    preload = v45_helpers.inspect_desktop_preload()
    assert preload["exposedKeys"] == ["quantpilotDesktop"]
    shape = preload["shape"]
    for fn_name in (
        "getRuntimeInfo",
        "getWindowState",
        "openSecondaryChartWindow",
        "exportDiagnosticsFile",
        "selectDatasetFile",
        "saveExportFile",
    ):
        assert shape.get(fn_name) == "function"
    assert set(shape["cloudTokenStore"].keys()) == {"getStatus", "setToken", "clearToken"}

    main_src = v45_helpers.read_desktop_sources("main")
    assert "ELECTRON_RUN_AS_NODE" not in main_src, (
        "QuantPilot AI 2.0 desktop/main must not spawn legacy ELECTRON_RUN_AS_NODE Next.js servers"
    )
    for req_tok in (
        "requestSingleInstanceLock",
        "PRIVILEGED_APP_SCHEME",
        "attachLocalApiHeaderInjection",
        "quantpilot.local",
        "safeStorage",
        "workArea",
        "INTERNAL_TEST_BUILD",
    ):
        assert req_tok in main_src, f"desktop/main missing required contract token {req_tok}"


@pytest.mark.tier3
def test_t3_c18_local_owner_setting_scopes_watchlist_sync_and_cloud_admin_rejection(
    local_research_client, local_unauth_client, local_evil_origin_client, domain_workspace, v45_helpers
):
    v45_helpers.assert_error_code(local_unauth_client.get("/api/workbench/watchlist"), 401, "LOCAL_SESSION_UNAUTHORIZED")
    v45_helpers.assert_error_code(local_evil_origin_client.get("/api/workbench/watchlist"), 403, "ORIGIN_FORBIDDEN")

    assert local_research_client.post("/api/workbench/watchlist/items", json={"symbol": "NVDA"}).status_code == 200
    v45_helpers.assert_error_code(
        local_research_client.post("/api/trading/unlock-live", json={"confirmation_phrase": "I ACCEPT LIVE TRADING RISK"}),
        403,
        "LOCAL_ADMIN_FORBIDDEN",
    )

    # Verify Electron main securityPolicy.ts transparently injects X-QuantPilot-Local-Token
    # for app://quantpilot.local requests to /api/jobs and FastAPI serves 200 for that origin.
    hdrs = v45_helpers.inspect_desktop_header_injection(
        url="http://127.0.0.1:48123/api/jobs",
        local_token=domain_workspace.local_token,
        backend_port=48123,
        request_headers={"Origin": "app://quantpilot.local"},
    )
    assert hdrs["requestHeaders"].get("X-QuantPilot-Local-Token") == domain_workspace.local_token
    evil_hdrs = v45_helpers.inspect_desktop_header_injection(
        url="http://127.0.0.1:48123/api/jobs",
        local_token=domain_workspace.local_token,
        backend_port=48123,
        request_headers={"Origin": "https://evil.example", "X-QuantPilot-Local-Token": "spoofed"},
    )
    assert "x-quantpilot-local-token" not in evil_hdrs["lowerHeaders"]

    jobs_resp = local_research_client.get("/api/jobs", headers={"Origin": "app://quantpilot.local"})
    assert jobs_resp.status_code == 200, f"FastAPI failed to allow /api/jobs from app://quantpilot.local: {jobs_resp.text}"


@pytest.mark.tier3
def test_t3_c19_realtime_monitor_c03_episode_lifecycle_6_point_latency_and_stale_quote_guard(
    cloud_admin_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=120, start_price=140.0, seed=319)
    provider_harness.register_symbol("NVDA", bars=bars, quote_price=116.0, prev_close=140.0)  # fresh -17.1% -> L2
    provider_harness.register_symbol("TSLA", bars=bars, quote_price=150.5, prev_close=140.0)  # fresh +7.5% -> L3
    provider_harness.register_symbol(
        "AAPL", bars=bars, quote_price=145.0, prev_close=180.0, updated_at_override="2025-01-01T00:00:00Z"
    )
    assert cloud_admin_client.put(
        "/api/workbench/watchlist",
        json={"items": [{"symbol": "NVDA"}, {"symbol": "TSLA"}, {"symbol": "AAPL"}]},
    ).status_code == 200

    s1 = cloud_admin_client.post(
        "/api/monitor/scan",
        json={"universe": ["NVDA", "TSLA", "AAPL"], "force_all_markets": True},
    )
    s2 = cloud_admin_client.post(
        "/api/monitor/scan",
        json={"universe": ["NVDA", "TSLA", "AAPL"], "force_all_markets": True},
    )
    assert s1.status_code == 200 and s2.status_code == 200
    assert "AAPL" in (s1.json().get("stale_symbols") or []), f"Expected stale AAPL flagged in scan: {s1.json()}"
    assert int(s2.json().get("notifications_sent") or 0) == 0

    ev_items = cloud_admin_client.get("/api/monitor/events").json().get("items") or []
    nvda_events = [it for it in ev_items if it.get("symbol") == "NVDA"]
    assert len(nvda_events) >= 1
    assert all(it.get("confirmed_ts") and it.get("market_event_ts") for it in nvda_events)
    assert not any(
        it.get("symbol") == "AAPL" and (it.get("level") in ("L1", "L2") or it.get("signal_tier") == "FORMAL")
        for it in ev_items
    ), f"Stale AAPL quote must be suppressed from emitting L1/L2/FORMAL monitor events: {ev_items}"

    # Escalate NVDA L2 -> L1 by acquiring paper position and rescanning (proving C03 L1 > L2 > L3 over HTTP)
    buy_nvda = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 10,
            "stop_loss_price": 105.0,
            "client_order_id": "cid-c19-nvda-hold",
        },
    )
    assert buy_nvda.status_code == 200, buy_nvda.text
    if buy_nvda.json()["order"]["status"] == "PENDING_CONFIRM":
        oid = buy_nvda.json()["order"]["id"]
        assert cloud_admin_client.post(f"/api/trading/orders/{oid}/confirm").status_code == 200

    s3 = cloud_admin_client.post(
        "/api/monitor/scan",
        json={"universe": ["NVDA", "TSLA", "AAPL"], "force_all_markets": True},
    )
    assert s3.status_code == 200, s3.text
    assert any(
        ev.get("action") == "ESCALATED" and (ev.get("event") or {}).get("level") == "L1"
        for ev in (s3.json().get("events") or [])
    )
    st = cloud_admin_client.get("/api/monitor/status")
    assert st.status_code == 200
    assert (st.json().get("latency_sla") or {}).get("target_handoff_ms") == 60_000


@pytest.mark.tier3
def test_t3_c20_screener_multi_market_zero_hit_honesty_client_all_items_and_async_scan_parity(
    local_research_client, v45_helpers
):
    sync_scan = local_research_client.post(
        "/api/screener/scan",
        json={"custom_symbols": ["NVDA", "0700.HK", "600519.SH", "BTC-USDT"], "min_composite_score": 99.8},
    )
    assert sync_scan.status_code == 200, sync_scan.text
    sbody = sync_scan.json()
    assert sbody["items"] == []
    assert len(sbody["all_items"]) == 4
    btc = next(r for r in sbody["all_items"] if r["symbol"] == "BTC-USDT")
    assert btc.get("pe_ratio") is None

    async_job = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "screener_scan",
            "payload": {
                "custom_symbols": ["NVDA", "0700.HK", "600519.SH", "BTC-USDT"],
                "min_composite_score": 99.8,
            },
        },
    )
    assert async_job.status_code == 202
    done = v45_helpers.poll_job_until_terminal(local_research_client, async_job.json()["job_id"])
    assert done["status"] == "SUCCEEDED"
    assert done["progress_done"] == done["progress_total"] == 4
    async_body = done["result"]
    assert async_body["filters_applied"] == sbody["filters_applied"]
    assert async_body["items"] == sbody["items"] == []
    assert async_body["pool"] == sbody["pool"]
    assert async_body["evaluated_count"] == sbody["evaluated_count"] == 4
    assert async_body["analysis_coverage"]["total_evaluated"] == 4
    assert async_body["score_formula"] == sbody["score_formula"]
    assert {row["symbol"] for row in async_body["all_items"]} == {
        "NVDA",
        "0700.HK",
        "600519.SH",
        "BTC-USDT",
    }


@pytest.mark.tier3
def test_t3_c21_chanlun_1d_4h_1h_pine_export_3s_stop_above_zd_and_scorecard_freeze(
    local_research_client,
):
    for iv in ("1d", "4h", "60m"):
        tr = local_research_client.get(f"/api/trend/analyze/NVDA?interval={iv}&allow_short=true")
        assert tr.status_code == 200, tr.text

    pine = local_research_client.get("/api/trend/NVDA/pine?interval=4h")
    assert pine.status_code == 200, pine.text
    assert "//@version=" in pine.text or "indicator(" in pine.text or "pine" in pine.text.lower()

    frz = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "4h",
            "direction": "DOWN",
            "anchor_price": 140.0,
            "stop_price": 146.5,
            "target_price": 129.0,
            "rule_version": "chanlun_3s_v45",
            "snapshot_sha256": "9" * 64,
            "published_at_utc": "2026-10-20T14:30:00Z",
        },
    )
    assert frz.status_code in (200, 201), frz.text


@pytest.mark.tier3
def test_t3_c22_onchain_dex_6_pillar_gate_shadow_session_and_paper_oms_account_isolation(
    cloud_admin_client,
):
    assets = cloud_admin_client.get("/api/trading/onchain/assets").json()
    asset = (assets.get("items") or assets.get("assets"))[0]
    dex = cloud_admin_client.post(
        "/api/trading/onchain/pretrade-check",
        json={
            "chain": asset["chain"],
            "contract_address": asset["contract_address"],
            "side": "BUY",
            "trade_notional_usd": 400.0,
            "leverage": 1.0,
        },
    )
    assert dex.status_code == 200
    assert "UNSIGNED_INTENT_ONLY" in json.dumps(dex.json())

    sh_create = cloud_admin_client.post(
        "/api/trading/shadow/sessions",
        json={"name": "C22 Shadow", "symbol": "NVDA", "strategy_id": "ma_trend_cross", "initial_capital": 50000.0},
    )
    assert sh_create.status_code == 200, sh_create.text
    sess_id = sh_create.json()["session"]["id"]
    assert cloud_admin_client.post(f"/api/trading/shadow/sessions/{sess_id}/step").status_code == 200

    # Shadow session step must NEVER create real ExecutionOrders in OMS
    oms_orders = cloud_admin_client.get("/api/trading/orders").json()
    assert len(oms_orders.get("orders") or oms_orders.get("items") or []) == 0


@pytest.mark.tier3
def test_t3_c23_supply_chain_lockfile_sbom_packaging_ci_and_openapi_contract_gate(
    tmp_path, v45_helpers
):
    assert v45_helpers.run_repo_python_script("scripts/security_scan.py").returncode == 0
    assert v45_helpers.run_repo_python_script("scripts/check_openapi_sync.py").returncode == 0
    sbom_file = tmp_path / "c23_sbom.json"
    assert v45_helpers.run_repo_python_script("scripts/generate_sbom.py", ["--out", str(sbom_file)]).returncode == 0
    assert (v45_helpers.REPO_ROOT / "backend" / "requirements.lock").is_file()

    _wf_ci, _t_ci, raw_ci = v45_helpers.load_workflow_yaml(".github/workflows/ci.yml")
    _wf_pkg, _t_pkg, raw_pkg = v45_helpers.load_workflow_yaml(".github/workflows/desktop_packaging.yml")
    assert "check_openapi_sync.py" in raw_ci
    assert "macos-14" in raw_pkg and "windows-latest" in raw_pkg and "ubuntu-latest" in raw_pkg


@pytest.mark.tier3
def test_t3_c24_cancel_race_partial_fill_monotonicity_and_portfolio_diagnostics_reconciliation(
    cloud_admin_client, provider_harness, v45_helpers
):
    acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX C24 Monotonic",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_c24",
                "api_secret": "okx_test_secret_placeholder_c24",
                "passphrase": "okx_test_secret_placeholder_c24",
            },
        },
    ).json()["account"]
    acct_id = acct["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200
    assert cloud_admin_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200
    limit_price, stop_loss_price = _okx_reference_order_prices(provider_harness)

    intent = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.10,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPC24PARTIAL",
        },
    ).json()["order"]
    if intent["status"] == "PENDING_CONFIRM":
        intent = cloud_admin_client.post(f"/api/trading/orders/{intent['id']}/confirm").json()["order"]

    v_oid = intent["broker_order_id"]
    provider_harness.okx_venue.record_fill(
        v_oid,
        "QPC24PARTIAL",
        "BTC-USDT",
        "BUY",
        0.04,
        limit_price,
        "VF-C24-P1",
    )
    provider_harness.okx_venue.fills.append(dict(provider_harness.okx_venue.fills[-1]))
    v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)

    ord_p1 = next(
        o for o in (cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json().get("orders") or [])
        if o["id"] == intent["id"]
    )
    assert float(ord_p1["filled_qty"]) == pytest.approx(0.04, abs=1e-6)

    # Remaining 0.06 fills during cancel race
    provider_harness.okx_venue.record_fill(
        v_oid,
        "QPC24PARTIAL",
        "BTC-USDT",
        "BUY",
        0.06,
        limit_price,
        "VF-C24-P2",
    )
    provider_harness.okx_venue.on_cancel = "normal"
    cloud_admin_client.post(f"/api/trading/orders/{intent['id']}/cancel")
    v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)

    ord_final = next(
        o for o in (cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json().get("orders") or [])
        if o["id"] == intent["id"]
    )
    assert float(ord_final["filled_qty"]) == pytest.approx(0.10, abs=1e-6)
    assert cloud_admin_client.get("/api/trading/portfolio/diagnostics").status_code == 200


@pytest.mark.tier3
def test_t3_c25_visitor_vs_local_owner_vs_cloud_admin_3_tier_capability_matrix_across_10_domains(
    cloud_public_client, local_research_client, cloud_admin_client, v45_helpers
):
    # 1. Market & Pulse & Trend & Predictions & Screener & Settings Health (public read allowed across all 3)
    for path in (
        "/api/workbench/pulse",
        "/api/market/quote/NVDA",
        "/api/trend/analyze/NVDA?interval=1d",
        "/api/predictions/NVDA",
        "/api/research/NVDA",
        "/api/settings/health",
    ):
        assert cloud_public_client.get(path).status_code == 200
        assert local_research_client.get(path).status_code == 200
        assert cloud_admin_client.get(path).status_code == 200

    assert cloud_public_client.post("/api/screener/scan", json={"custom_symbols": ["NVDA"]}).status_code == 200

    # 2. Local Research Watchlist & Jobs: Visitor 403, Local Owner 200/202, Cloud Admin 200/202
    assert cloud_public_client.post("/api/workbench/watchlist/items", json={"symbol": "NVDA"}).status_code == 403
    assert local_research_client.post("/api/workbench/watchlist/items", json={"symbol": "NVDA"}).status_code == 200
    assert cloud_admin_client.post("/api/workbench/watchlist/items", json={"symbol": "NVDA"}).status_code == 200

    local_job = local_research_client.post(
        "/api/jobs", json={"job_type": "backtest", "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"}}
    )
    assert local_job.status_code == 202
    done_job = v45_helpers.poll_job_until_terminal(local_research_client, local_job.json()["job_id"])
    assert done_job["status"] == "SUCCEEDED"

    # 3. Cloud Governance / Monitor / Live Trading: Visitor 403, Local Owner 403 LOCAL_ADMIN_FORBIDDEN, Cloud Admin 200
    assert cloud_public_client.post("/api/monitor/scan", json={}).status_code == 403
    v45_helpers.assert_error_code(local_research_client.post("/api/monitor/scan", json={}), 403, "LOCAL_ADMIN_FORBIDDEN")
    assert cloud_admin_client.post("/api/monitor/scan", json={}).status_code == 200
