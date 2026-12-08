"""Tier 5 Adversarial Security, Isolation & Contract Verification Suite (QuantPilot AI v4.5.0).

Explicitly probes high-impact adversarial attack surfaces:
  1. Cross-domain Origin spoofing & token brute-force against local loopback research API
  2. Privilege escalation attempts from `local_research` into cloud live trading / monitor / kill-switch
  3. Sync tampering: all 4 formal object types (including case variants) & stale-version 409 conflicts
  4. Diagnostics export canary secret-leak verification across LLM, email, and SMTP credentials
  5. `USER_IMPORTED` dataset strict isolation from official market data and formal signals
  6. Path traversal & malformed symbol injection resistance across market endpoints
  7. OMS duplicate `client_order_id` idempotency + Kill-Switch immediate halt without force-liquidation
  8. Health / reachability endpoints never disclose `LOCAL_SESSION_TOKEN` or database credentials
"""

from __future__ import annotations

import json
import urllib.parse

import pytest


@pytest.mark.tier5
@pytest.mark.parametrize(
    "evil_origin",
    [
        "https://127.0.0.1.attacker.example",
        "http://localhost.evil.test:3000",
        "https://evil.example",
        "null",
        "file://",
        "http://127.0.0.1@evil.example",
    ],
)
def test_t5_adv01_cross_domain_origin_spoofing_and_forged_tokens_blocked(
    local_research_client, local_unauth_client, evil_origin: str, v45_helpers
):
    # Spoofed Origin header even WITH a valid local session token MUST fail with 403 ORIGIN_FORBIDDEN
    r_origin = local_research_client.get(
        "/api/workbench/watchlist",
        headers={"Origin": evil_origin},
    )
    v45_helpers.assert_error_code(r_origin, 403, "ORIGIN_FORBIDDEN")

    # Missing or forged X-Local-Session-Token MUST fail with 401 LOCAL_SESSION_UNAUTHORIZED
    r_missing = local_unauth_client.get("/api/workbench/watchlist")
    v45_helpers.assert_error_code(r_missing, 401, "LOCAL_SESSION_UNAUTHORIZED")

    r_forged = local_unauth_client.get(
        "/api/workbench/watchlist",
        headers={"X-Local-Session-Token": "qp_forged_token_00000000000000000000"},
    )
    v45_helpers.assert_error_code(r_forged, 401, "LOCAL_SESSION_UNAUTHORIZED")


@pytest.mark.tier5
def test_t5_adv02_local_research_cannot_escalate_to_cloud_live_or_monitor(
    local_research_client, v45_helpers
):
    # Local desktop owner can NEVER trigger cloud monitor scans or live trading / kill-switch controls
    r_scan = local_research_client.post("/api/monitor/scan", json={})
    v45_helpers.assert_error_code(r_scan, 403, "LOCAL_ADMIN_FORBIDDEN")

    r_live = local_research_client.post(
        "/api/trading/accounts",
        json={
            "name": "Adversarial Live Escape",
            "broker": "okx",
            "environment": "LIVE",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_adv_placeholder_key",
                "api_secret": "okx_adv_placeholder_secret",
                "passphrase": "okx_adv_placeholder_pass",
            },
        },
    )
    v45_helpers.assert_error_code(r_live, 403, "LOCAL_ADMIN_FORBIDDEN")

    r_ks = local_research_client.post(
        "/api/trading/kill-switch",
        json={"active": True, "scope": "live", "reason": "adversarial local escalation attempt"},
    )
    v45_helpers.assert_error_code(r_ks, 403, "LOCAL_ADMIN_FORBIDDEN")

    r_live_order = local_research_client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 1,
            "broker": "okx",
            "environment": "LIVE",
        },
    )
    v45_helpers.assert_error_code(r_live_order, 403, "LOCAL_ADMIN_FORBIDDEN")


@pytest.mark.tier5
def test_t5_adv03_sync_blocks_all_formal_objects_and_enforces_409_conflict_diff(
    cloud_admin_client, v45_helpers
):
    # Formal cloud-authoritative objects MUST be rejected with 403 FORMAL_OBJECT_SYNC_FORBIDDEN
    for idx, formal_type in enumerate(
        (
            "strategy_version",
            "STRATEGY_VERSION",
            "risk_policy",
            "strategy_approval",
            "execution_order",
            "validation_report",
            "kill_switch",
        )
    ):
        resp = cloud_admin_client.post(
            "/api/sync/push",
            json={
                "operation_id": f"op-adv-formal-{idx}",
                "object_type": formal_type,
                "object_id": f"adv-{formal_type.lower()}-1",
                "base_version": 0,
                "payload": {"tampered": True},
            },
        )
        v45_helpers.assert_error_code(resp, 403, "FORMAL_OBJECT_SYNC_FORBIDDEN")

    # Optimistic concurrency: stale base_version MUST return 409 SYNC_VERSION_CONFLICT with both payloads intact
    first = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-adv-wl-1",
            "object_type": "watchlist",
            "object_id": "adv-conflict-wl",
            "base_version": 0,
            "payload": {"symbols": ["NVDA", "AAPL"]},
        },
    )
    assert first.status_code == 200, first.text

    second = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-adv-wl-2",
            "object_type": "watchlist",
            "object_id": "adv-conflict-wl",
            "base_version": 1,
            "payload": {"symbols": ["NVDA", "AAPL", "MSFT"]},
        },
    )
    assert second.status_code == 200, second.text

    stale = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-adv-wl-stale",
            "object_type": "watchlist",
            "object_id": "adv-conflict-wl",
            "base_version": 1,
            "payload": {"symbols": ["BTC-USDT"]},
        },
    )
    v45_helpers.assert_error_code(stale, 409, "SYNC_VERSION_CONFLICT")
    body_text = stale.text
    assert "MSFT" in body_text and "BTC-USDT" in body_text


@pytest.mark.tier5
def test_t5_adv04_diagnostics_export_zero_secret_leak_under_canary_poisoning(
    monkeypatch, cloud_admin_client, v45_helpers
):
    canaries = {
        "llm": "sk-placeholder-t5-canary-99999999",
        "resend": "re_placeholder_t5_canary_99999999",
        "smtp": "smtp_placeholder_t5_canary_pass_99",
    }
    v45_helpers.configure_llm_env(monkeypatch, api_key=canaries["llm"])
    v45_helpers.configure_email_env(monkeypatch, resend_api_key=canaries["resend"])
    monkeypatch.setenv("SMTP_PASSWORD", canaries["smtp"])

    resp = cloud_admin_client.get(
        "/api/settings/diagnostics/export",
        headers={"X-Request-Id": "req-t5-adv04"},
    )
    assert resp.status_code == 200, resp.text
    for label, secret in canaries.items():
        assert secret not in resp.text, f"Canary secret '{label}' leaked in diagnostics export!"
    assert "Traceback (most recent call last)" not in resp.text


@pytest.mark.tier5
def test_t5_adv05_user_imported_dataset_strictly_isolated_from_official_signals(
    local_research_client,
):
    csv_payload = (
        "date,open,high,low,close,volume\n"
        "2026-09-01,10.0,10.5,9.8,10.2,100000\n"
        "2026-09-02,10.2,11.0,10.1,10.9,120000\n"
        "2026-09-03,10.9,12.0,10.8,11.8,150000\n"
    )
    imp = local_research_client.post(
        "/api/market/datasets/import",
        files={"file": ("adv_custom.csv", csv_payload.encode("utf-8"), "text/csv")},
        data={"symbol": "ADVCUST", "market": "US", "interval": "1d"},
    )
    assert imp.status_code == 200, imp.text
    meta = imp.json()
    assert meta.get("source_id") == "USER_IMPORTED"
    assert meta.get("allow_formal_signals") is False
    assert meta.get("row_count") == 3

    # Formal active signals MUST NEVER cite or promote USER_IMPORTED custom datasets
    sig = local_research_client.get("/api/signals/active")
    assert sig.status_code == 200, sig.text
    assert "ADVCUST" not in sig.text


@pytest.mark.tier5
@pytest.mark.parametrize(
    "bad_symbol",
    [
        "../../etc/passwd",
        "..\\vault.key",
        "NVDA/../../.env",
        "AAPL;DROP TABLE bars;--",
    ],
)
def test_t5_adv06_path_traversal_and_malformed_symbol_injection_safe(
    local_research_client, bad_symbol: str
):
    encoded = urllib.parse.quote(bad_symbol, safe="")
    r = local_research_client.get(f"/api/market/bars/{encoded}?period=1mo")
    assert r.status_code < 500, f"Unhandled 500 on malformed symbol {bad_symbol!r}: {r.text}"
    assert "root:x:0:0" not in r.text
    assert "INTERNAL_SERVICE_SECRET" not in r.text


@pytest.mark.tier5
def test_t5_adv07_oms_duplicate_client_order_id_dedupe_and_kill_switch_block(
    cloud_admin_client, provider_harness
):
    acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX T5 Adv Paper",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_adv_key_placeholder_07",
                "api_secret": "okx_adv_secret_placeholder_07",
                "passphrase": "okx_adv_secret_placeholder_07",
            },
        },
    ).json()["account"]
    acct_id = acct["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200
    assert cloud_admin_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200

    intent_body = {
        "account_id": acct_id,
        "symbol": "BTC-USDT",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 0.02,
        "limit_price": 67000.0,
        "stop_loss_price": 64000.0,
        "client_order_id": "QPT5DEDUPE01",
    }
    first = cloud_admin_client.post("/api/trading/orders/intent", json=intent_body)
    assert first.status_code == 200, first.text
    dup = cloud_admin_client.post("/api/trading/orders/intent", json=intent_body)
    assert dup.status_code in (200, 409)
    orders = cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json().get("orders") or []
    matching = [o for o in orders if o.get("client_order_id") == "QPT5DEDUPE01"]
    assert len(matching) == 1, f"Duplicate client_order_id created {len(matching)} orders!"

    # Activate kill-switch and verify subsequent new order is rejected while existing positions aren't liquidated
    ks = cloud_admin_client.post("/api/trading/kill-switch", json={"active": True, "reason": "T5 adv halt"})
    assert ks.status_code == 200 and ks.json()["scope"]["liquidates_existing_positions"] is False

    blocked = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={**intent_body, "client_order_id": "QPT5AFTERKS"},
    )
    assert blocked.status_code in (400, 403, 409, 423) or (
        blocked.status_code == 200
        and (blocked.json().get("order") or {}).get("status") in ("RISK_REJECTED", "REJECTED", "BLOCKED")
    )


@pytest.mark.tier5
def test_t5_adv08_health_and_reachability_never_disclose_tokens_or_db_credentials(
    local_research_client, v45_helpers
):
    h = local_research_client.get("/api/settings/health")
    r = local_research_client.get("/api/settings/reachability")
    assert h.status_code == 200 and r.status_code == 200
    assert set((h.json().get("subsystems_v2") or {}).keys()) == set(v45_helpers.SUBSYSTEMS_V2_KEYS)
    combined = json.dumps({"health": h.json(), "reachability": r.json()})
    for sensitive in ("LOCAL_SESSION_TOKEN", "INTERNAL_SERVICE_SECRET", "BETTER_AUTH_SECRET", "postgresql://"):
        assert sensitive not in combined
