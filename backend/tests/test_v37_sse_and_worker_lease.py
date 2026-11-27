"""Offline regression tests for v3.7 PR-C:
1. Distributed Worker Lease Lock (`sentinel.lease_lock` + `worker.py` contention guard)
2. Lightweight serverless-safe SSE quote stream (`GET /api/market/stream` + `PUBLIC_READ_ROUTES`)
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

import worker
from main import app
from security.service_auth import PUBLIC_READ_ROUTES
from sentinel.lease_lock import (
    acquire_worker_lease,
    get_lease_status,
    release_worker_lease,
    renew_worker_lease,
)


def test_worker_lease_contention_expiry_renewal_and_force(tmp_path):
    db_file = tmp_path / "lease_test.db"
    eng = create_engine(f"sqlite:///{db_file}", future=True)
    t0 = datetime(2026, 11, 27, 6, 0, 0, tzinfo=timezone.utc)

    # 1. Worker A acquires fresh lease for 120s
    claim_a = acquire_worker_lease(
        "worker:sync",
        ttl_seconds=120,
        owner_id="worker-A",
        target_engine=eng,
        now_override=t0,
    )
    assert claim_a["acquired"] is True
    assert claim_a["owner_id"] == "worker-A"

    # 2. Worker B attempts to acquire 30s later -> rejected cleanly with holder info
    claim_b = acquire_worker_lease(
        "worker:sync",
        ttl_seconds=120,
        owner_id="worker-B",
        target_engine=eng,
        now_override=t0 + timedelta(seconds=30),
    )
    assert claim_b["acquired"] is False
    assert claim_b["holder"] is not None
    assert claim_b["holder"]["owner_id"] == "worker-A"

    # 3. Wrong owner cannot renew or release Worker A's lease
    assert renew_worker_lease("worker:sync", "worker-B", ttl_seconds=120, target_engine=eng, now_override=t0) is False
    assert release_worker_lease("worker:sync", "worker-B", target_engine=eng) is False

    # 4. Worker A renews at t0 + 90s for another 120s (now expires at t0 + 210s)
    assert (
        renew_worker_lease(
            "worker:sync",
            "worker-A",
            ttl_seconds=120,
            target_engine=eng,
            now_override=t0 + timedelta(seconds=90),
        )
        is True
    )

    # At t0 + 150s (past original 120s, before renewed 210s), Worker B is still blocked!
    claim_b_mid = acquire_worker_lease(
        "worker:sync",
        ttl_seconds=120,
        owner_id="worker-B",
        target_engine=eng,
        now_override=t0 + timedelta(seconds=150),
    )
    assert claim_b_mid["acquired"] is False

    # 5. Once lease expires at t0 + 220s, Worker B takes over atomically
    claim_b_after = acquire_worker_lease(
        "worker:sync",
        ttl_seconds=60,
        owner_id="worker-B",
        target_engine=eng,
        now_override=t0 + timedelta(seconds=220),
    )
    assert claim_b_after["acquired"] is True
    assert get_lease_status("worker:sync", target_engine=eng)["owner_id"] == "worker-B"

    # 6. Operator force takeover overrides unexpired lease
    claim_force = acquire_worker_lease(
        "worker:sync",
        ttl_seconds=60,
        owner_id="worker-ops",
        force=True,
        target_engine=eng,
        now_override=t0 + timedelta(seconds=225),
    )
    assert claim_force["acquired"] is True
    assert get_lease_status("worker:sync", target_engine=eng)["owner_id"] == "worker-ops"

    # 7. Clean release resets expiry to epoch so next worker can acquire immediately
    assert release_worker_lease("worker:sync", "worker-ops", target_engine=eng) is True
    claim_next = acquire_worker_lease(
        "worker:sync",
        ttl_seconds=60,
        owner_id="worker-C",
        target_engine=eng,
        now_override=t0 + timedelta(seconds=226),
    )
    assert claim_next["acquired"] is True


def test_worker_run_sync_skips_when_lease_held():
    # Hold the global worker:sync lease as a simulated peer container
    held = acquire_worker_lease("worker:sync", ttl_seconds=300, owner_id="peer-container-1")
    assert held["acquired"] is True
    try:
        with patch("worker.gateway.get_quote") as quote_fn, patch(
            "worker.dispatcher.scan_and_dispatch_signals"
        ) as alert_fn:
            res = worker.run_sync(include_alerts=True, archive_r2=False)
            assert res["skipped"] is True
            assert res["reason"] == "LEASE_HELD"
            assert quote_fn.call_count == 0
            assert alert_fn.call_count == 0
    finally:
        release_worker_lease("worker:sync", "peer-container-1")


def test_sse_market_stream_frames_and_bounds():
    assert "/api/market/stream" in PUBLIC_READ_ROUTES

    fake_quotes = {
        "NVDA": {
            "symbol": "NVDA",
            "price": 142.5,
            "change": 2.1,
            "change_percent": 1.5,
            "currency": "USD",
            "quality_status": "REALTIME",
            "source": "mock_feed",
        },
        "0700.HK": {
            "symbol": "0700.HK",
            "price": 418.2,
            "change": -3.4,
            "change_percent": -0.81,
            "currency": "HKD",
            "quality_status": "DELAYED",
            "source": "mock_feed",
        },
    }

    client = TestClient(app)
    with patch("api.market.gateway.get_quote", side_effect=lambda s: fake_quotes[s]):
        with client.stream(
            "GET",
            "/api/market/stream?symbols=NVDA,0700.HK&max_events=2&interval=0.05",
        ) as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")
            assert resp.headers.get("x-accel-buffering") == "no"
            body = "".join(resp.iter_text())

    assert "retry:" in body
    assert "event: quotes" in body
    assert "event: end" in body

    data_lines = [
        line[len("data: ") :]
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    # 2 quote bursts + 1 end event
    assert len(data_lines) == 3
    first_burst = json.loads(data_lines[0])
    assert first_burst["seq"] == 1
    assert len(first_burst["quotes"]) == 2
    assert first_burst["quotes"][0]["symbol"] == "NVDA"
    assert first_burst["quotes"][1]["symbol"] == "0700.HK"
    end_frame = json.loads(data_lines[-1])
    assert end_frame["reason"] == "burst_complete"

    # Reject >12 symbols cleanly with HTTP 400
    too_many = ",".join(
        ["NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "SPY", "QQQ", "DIA", "AMD", "AVGO", "NFLX"]
    )
    bad = client.get(f"/api/market/stream?symbols={too_many}")
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "TOO_MANY_SYMBOLS"
