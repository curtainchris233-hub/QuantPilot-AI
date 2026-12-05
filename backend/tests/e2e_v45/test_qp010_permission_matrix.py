"""QP-010 route permission matrix and health consistency evidence.

The cloud gateway authenticates a trusted BFF with a service secret and a
caller role.  Local research authenticates a per-launch loopback token.  This
module exercises the real FastAPI dependency chain for every registered API
route and stops immediately after authentication so no route handler can
perform business mutations (including live-order submission).
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import pytest
from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

from security import service_auth
from security import local_auth


AUTH_PROBE_STATUS = 418
AUTH_PROBE_CODE = "AUTH_PROBE_PASSED"

# Independent review snapshot for QP-010.  The route matrix must be derived
# from this test-owned approval list, not from the production whitelist that
# it is supposed to audit.  Any route added to or removed from production
# public access requires an explicit change to this list and a new review.
APPROVED_PUBLIC_READ_ROUTES: frozenset[str] = frozenset(
    {
        "/api/backtest/runtime-health",
        "/api/backtest/strategies",
        "/api/engine/autopilot/arena",
        "/api/engine/autopilot/daily-brief",
        "/api/engine/autopilot/email-vault",
        "/api/engine/autopilot/monitor-feed",
        "/api/engine/autopilot/status",
        "/api/engine/copilot/presets",
        "/api/engine/deployments",
        "/api/engine/deployments/deviation-audit",
        "/api/engine/deployments/{deployment_id}/virtual-account",
        "/api/engine/dsl/spec",
        "/api/engine/factors/catalog",
        "/api/engine/factors/studies",
        "/api/engine/formal-signals",
        "/api/engine/library",
        "/api/engine/library/{kind}/{template_id}",
        "/api/engine/patterns",
        "/api/engine/portfolio/templates",
        "/api/engine/quant-analysis/radar",
        "/api/engine/quant-analysis/{symbol}",
        "/api/engine/research/trials",
        "/api/engine/shadow-arena/audit-log",
        "/api/engine/signals/catalog",
        "/api/engine/sources",
        "/api/engine/universes",
        "/api/engine/versions",
        "/api/engine/versions/{version_id}",
        "/api/intelligence/anomalies",
        "/api/intelligence/candidate-factors",
        "/api/intelligence/company-events/{symbol}",
        "/api/intelligence/data-catalog",
        "/api/intelligence/industry-kpis",
        "/api/intelligence/news",
        "/api/intelligence/rotation",
        "/api/intelligence/short-otc/{symbol}",
        "/api/intelligence/themes",
        "/api/market/bars/{symbol}",
        "/api/market/data-quality/{symbol}",
        "/api/market/fundamentals/{symbol}",
        "/api/market/fx-rates",
        "/api/market/guards/{symbol}",
        "/api/market/macro",
        "/api/market/macro-calendar",
        "/api/market/options/{symbol}",
        "/api/market/overview",
        "/api/market/providers/catalog",
        "/api/market/quote/{symbol}",
        "/api/market/quotes",
        "/api/market/regime",
        "/api/market/sectors",
        "/api/market/snapshots/{symbol}",
        "/api/market/sr-anchors/{symbol}",
        "/api/market/status",
        "/api/market/stream",
        "/api/market/temperature",
        "/api/orderflow/{symbol}",
        "/api/predictions/ablation",
        "/api/predictions/radar",
        "/api/predictions/{symbol}",
        "/api/research/{symbol}",
        "/api/scoring/evaluate/{symbol}",
        "/api/scoring/history/{symbol}",
        "/api/screener/universe",
        "/api/search",
        "/api/securities/coverage",
        "/api/securities/search",
        "/api/settings/health",
        "/api/settings/reachability",
        "/api/signals/calibration",
        "/api/signals/webhook/events",
        "/api/signals/weekly-digest",
        "/api/strategy-lab/factors",
        "/api/strategy-lab/families",
        "/api/strategy-lab/rd/sandbox-spec",
        "/api/trading/onchain/assets",
        "/api/trading/portfolio/diagnostics",
        "/api/trend/analyze/{symbol}",
        "/api/trend/{symbol}/pine",
        "/api/workbench/pulse",
    }
)

APPROVED_PUBLIC_COMPUTE_ROUTES: frozenset[str] = frozenset(
    {
        "/api/backtest/batch-validate",
        "/api/backtest/cash-parking",
        "/api/backtest/monte-carlo",
        "/api/backtest/param-heatmap",
        "/api/backtest/run",
        "/api/backtest/walk-forward",
        "/api/engine/backtest/portfolio",
        "/api/engine/compile",
        "/api/engine/copilot/synthesize",
        "/api/engine/dsl/evaluate",
        "/api/engine/evolution/run",
        "/api/engine/factors/evaluate",
        "/api/engine/indicators/preview",
        "/api/engine/patterns/scan",
        "/api/engine/portfolio/validate-matrix",
        "/api/engine/signals/backtest",
        "/api/engine/signals/scan",
        "/api/intelligence/analyze-event",
        "/api/scoring/custom-evaluate",
        "/api/screener/scan",
        "/api/strategy-lab/factors/evaluate",
        "/api/trading/onchain/pretrade-check",
        "/api/trading/portfolio/diagnostics",
    }
)

# Public shadow PATCH mutations are intentionally not approved for this release.
APPROVED_PUBLIC_SHADOW_PATCH_ROUTES: frozenset[str] = frozenset()

APPROVED_WEBHOOK_HMAC_ROUTES: frozenset[str] = frozenset(
    {
        "/api/signals/webhook/tradingview",
    }
)


def _iter_registered_api_routes() -> List[Tuple[str, Tuple[str, ...]]]:
    """Return every concrete API route/method pair, including lazily included routers."""
    from main import app

    rows: Dict[Tuple[str, str], None] = {}
    seen: set[int] = set()

    def add_route(path: str, methods: Iterable[str]) -> None:
        if not path or path == "/healthz":
            return
        for method in methods:
            method_u = str(method).upper()
            if method_u in {"HEAD", "OPTIONS"}:
                continue
            rows[(method_u, path)] = None

    def walk(route: Any) -> None:
        if id(route) in seen:
            return
        seen.add(id(route))
        if isinstance(route, APIRoute):
            add_route(route.path, route.methods or ())
            return
        effective = getattr(route, "effective_route_contexts", None)
        if callable(effective):
            for context in effective():
                if isinstance(context.original_route, APIRoute):
                    add_route(context.path or context.original_route.path, context.methods or ())
                else:
                    walk(context.original_route)

    for route in app.routes:
        walk(route)

    return sorted(rows.keys(), key=lambda item: (item[1], item[0]))


def _concrete_path(template: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", template)


def _error_code(response: Any) -> str | None:
    try:
        body = response.json()
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    if isinstance(body.get("code"), str) and body["code"]:
        return body["code"]
    detail = body.get("detail")
    if isinstance(detail, dict) and isinstance(detail.get("code"), str):
        return detail["code"]
    if isinstance(detail, str) and detail:
        return detail
    return None


def _is_public_cloud_route(method: str, path: str) -> bool:
    method_u = method.upper()
    return (
        (method_u in {"GET", "HEAD"} and path in APPROVED_PUBLIC_READ_ROUTES)
        or (method_u == "POST" and path in APPROVED_PUBLIC_COMPUTE_ROUTES)
        or (method_u == "PATCH" and path in APPROVED_PUBLIC_SHADOW_PATCH_ROUTES)
        or (method_u == "POST" and path in APPROVED_WEBHOOK_HMAC_ROUTES)
    )


def _is_local_forbidden_route(method: str, path: str) -> bool:
    return (method.upper(), path) in local_auth.LOCAL_ADMIN_FORBIDDEN_ROUTES


def _report_dir() -> Path | None:
    report_dir = os.environ.get("QP010_MATRIX_REPORT_DIR", "").strip()
    if not report_dir:
        return None
    return Path(report_dir)


def _write_json_report(name: str, payload: Dict[str, Any]) -> None:
    out_dir = _report_dir()
    if out_dir is None:
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_matrix_report(name: str, rows: List[Dict[str, Any]], route_count: int) -> None:
    out_dir = _report_dir()
    if out_dir is None:
        return
    passed = sum(1 for row in rows if row["ok"])
    failed = len(rows) - passed
    payload = {
        "name": name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "isolated in-process FastAPI TestClient; auth-only probe; no external network; no live orders",
        "route_method_rows": route_count,
        "checks": len(rows),
        "passed": passed,
        "failed": failed,
        "skipped": 0,
        "rows": rows,
    }
    _write_json_report(name, payload)


def _assert_matrix(rows: List[Dict[str, Any]], name: str, route_count: int) -> None:
    _write_matrix_report(name, rows, route_count)
    failures = [row for row in rows if not row["ok"]]
    if failures:
        sample = json.dumps(failures[:10], ensure_ascii=False, indent=2)
        pytest.fail(f"{name}: {len(failures)} permission checks failed\n{sample}")


@pytest.fixture
def auth_only_probe():
    """Keep the real gateway dependency and stop immediately after it succeeds.

    This fixture intentionally audits routing and authentication only.  The
    release-gate behavior of public handlers (writes, private reads, and
    data-source authorization) is covered by the dedicated security tests in
    ``backend/tests/test_qp38_security_gates.py`` and its peer modules.
    """
    from main import app

    original = service_auth.require_gateway_access

    def probe(request: Request) -> None:
        original(request)
        raise HTTPException(
            status_code=AUTH_PROBE_STATUS,
            detail={
                "code": AUTH_PROBE_CODE,
                "method": request.method,
                "path": request.url.path,
            },
        )

    app.dependency_overrides[original] = probe
    try:
        yield
    finally:
        app.dependency_overrides.pop(original, None)


def test_qp010_public_route_approval_list_matches_production_exactly():
    """Any public-route expansion or removal requires an explicit test approval."""
    assert service_auth.PUBLIC_READ_ROUTES == set(APPROVED_PUBLIC_READ_ROUTES)
    assert service_auth.PUBLIC_COMPUTE_ROUTES == set(APPROVED_PUBLIC_COMPUTE_ROUTES)
    assert service_auth.PUBLIC_SHADOW_PATCH_ROUTES == set(
        APPROVED_PUBLIC_SHADOW_PATCH_ROUTES
    )
    assert service_auth.WEBHOOK_HMAC_ROUTES == set(APPROVED_WEBHOOK_HMAC_ROUTES)


def test_qp010_cloud_permission_matrix_covers_every_registered_route(
    cloud_admin_client,
    cloud_public_client,
    cloud_unauth_client,
    auth_only_probe,
):
    route_methods = _iter_registered_api_routes()
    assert len(route_methods) >= 250

    identities = [
        ("missing_service_secret", cloud_unauth_client, None),
        (
            "rotated_or_expired_service_secret",
            cloud_admin_client,
            {"X-QuantPilot-Service-Secret": "qp010_rotated_out_service_secret_000001"},
        ),
        ("no_permission_public_user", cloud_public_client, None),
        ("valid_admin", cloud_admin_client, None),
    ]

    rows: List[Dict[str, Any]] = []
    for method, path in route_methods:
        public_allowed = _is_public_cloud_route(method, path)
        for identity, client, extra_headers in identities:
            if identity in {"missing_service_secret", "rotated_or_expired_service_secret"}:
                expected_status, expected_code = 401, "GATEWAY_REQUIRED"
            elif identity == "valid_admin":
                expected_status, expected_code = AUTH_PROBE_STATUS, AUTH_PROBE_CODE
            elif public_allowed:
                expected_status, expected_code = AUTH_PROBE_STATUS, AUTH_PROBE_CODE
            else:
                expected_status, expected_code = 403, "ADMIN_ROLE_REQUIRED"

            response = client.request(
                method,
                _concrete_path(path),
                headers=extra_headers,
                json={} if method in {"POST", "PUT", "PATCH"} else None,
            )
            actual_code = _error_code(response)
            rows.append(
                {
                    "identity": identity,
                    "method": method,
                    "route": path,
                    "public_allowed": public_allowed,
                    "expected_status": expected_status,
                    "actual_status": response.status_code,
                    "expected_code": expected_code,
                    "actual_code": actual_code,
                    "ok": response.status_code == expected_status and actual_code == expected_code,
                }
            )

    _assert_matrix(rows, "cloud_permission_matrix", len(route_methods))


def test_qp010_local_owner_permission_matrix_covers_every_registered_route(
    local_research_client,
    local_unauth_client,
    auth_only_probe,
):
    route_methods = _iter_registered_api_routes()
    assert len(route_methods) >= 250
    stale_token = "qp010_rotated_out_local_session_token_000000000001"

    identities = [
        ("valid_local_owner", local_research_client, None),
        ("missing_local_token", local_unauth_client, None),
        (
            "rotated_or_expired_local_token",
            local_research_client,
            {"X-QuantPilot-Local-Token": stale_token},
        ),
    ]

    rows: List[Dict[str, Any]] = []
    for method, path in route_methods:
        forbidden = _is_local_forbidden_route(method, path)
        for identity, client, extra_headers in identities:
            if identity == "valid_local_owner":
                if forbidden:
                    expected_status, expected_code = 403, "LOCAL_ADMIN_FORBIDDEN"
                else:
                    expected_status, expected_code = AUTH_PROBE_STATUS, AUTH_PROBE_CODE
            else:
                expected_status, expected_code = 401, "LOCAL_SESSION_UNAUTHORIZED"

            response = client.request(
                method,
                _concrete_path(path),
                headers=extra_headers,
                json={} if method in {"POST", "PUT", "PATCH"} else None,
            )
            actual_code = _error_code(response)
            rows.append(
                {
                    "identity": identity,
                    "method": method,
                    "route": path,
                    "local_admin_forbidden": forbidden,
                    "expected_status": expected_status,
                    "actual_status": response.status_code,
                    "expected_code": expected_code,
                    "actual_code": actual_code,
                    "ok": response.status_code == expected_status and actual_code == expected_code,
                }
            )

    _assert_matrix(rows, "local_owner_permission_matrix", len(route_methods))


def test_qp010_admin_can_read_supervision_data_but_public_cannot(
    cloud_admin_client,
    cloud_public_client,
    local_research_client,
):
    observed: List[Dict[str, Any]] = []

    def record(identity: str, path: str, response: Any) -> None:
        observed.append(
            {
                "identity": identity,
                "method": "GET",
                "route": path,
                "status": response.status_code,
                "code": _error_code(response),
            }
        )

    for path in ("/api/monitor/status", "/api/trading/portfolio/overview"):
        admin_resp = cloud_admin_client.get(path)
        assert admin_resp.status_code == 200, (path, admin_resp.status_code, admin_resp.text[:500])
        record("valid_admin", path, admin_resp)

        public_resp = cloud_public_client.get(path)
        assert public_resp.status_code == 403, (path, public_resp.status_code, public_resp.text[:500])
        assert _error_code(public_resp) == "ADMIN_ROLE_REQUIRED"
        record("no_permission_public_user", path, public_resp)

    local_resp = local_research_client.get("/api/trading/portfolio/overview")
    assert local_resp.status_code == 200, local_resp.text[:500]
    record("valid_local_owner", "/api/trading/portfolio/overview", local_resp)

    diagnostics = cloud_admin_client.get("/api/settings/diagnostics/export")
    assert diagnostics.status_code == 200, diagnostics.text[:500]
    record("valid_admin", "/api/settings/diagnostics/export", diagnostics)
    denied_diagnostics = cloud_public_client.get("/api/settings/diagnostics/export")
    assert denied_diagnostics.status_code == 403
    assert _error_code(denied_diagnostics) == "ADMIN_ROLE_REQUIRED"
    record("no_permission_public_user", "/api/settings/diagnostics/export", denied_diagnostics)

    admin_private = cloud_admin_client.get("/api/workbench/pulse?scope=PRIVATE_OWNER")
    assert admin_private.status_code == 200, admin_private.text[:500]
    record("valid_admin_private_scope", "/api/workbench/pulse?scope=PRIVATE_OWNER", admin_private)
    public_private = cloud_public_client.get("/api/workbench/pulse?scope=PRIVATE_OWNER")
    assert public_private.status_code == 403
    assert _error_code(public_private) == "ADMIN_ROLE_REQUIRED"
    record("no_permission_public_user", "/api/workbench/pulse?scope=PRIVATE_OWNER", public_private)
    local_cloud_scope = local_research_client.get("/api/workbench/pulse?scope=CLOUD_ADMIN")
    assert local_cloud_scope.status_code == 403
    assert _error_code(local_cloud_scope) == "LOCAL_ADMIN_FORBIDDEN"
    record("valid_local_owner_cloud_scope", "/api/workbench/pulse?scope=CLOUD_ADMIN", local_cloud_scope)

    _write_json_report("supervision_access", {"checks": observed})


def test_qp010_rotated_sessions_are_rejected_and_new_credentials_work(
    domain_workspace,
    cloud_admin_client,
    local_research_client,
):
    old_local_token = domain_workspace.local_token
    new_local_token = "qp010_new_local_session_token_000000000000000001"
    try:
        assert local_research_client.get("/api/settings/health").status_code == 200
        domain_workspace._set_env_and_setting("LOCAL_SESSION_TOKEN", new_local_token, new_local_token)
        old_local = local_research_client.get("/api/settings/health")
        assert old_local.status_code == 401
        assert _error_code(old_local) == "LOCAL_SESSION_UNAUTHORIZED"
        new_local = local_research_client.get(
            "/api/settings/health",
            headers={
                "X-QuantPilot-Local-Token": new_local_token,
                "Origin": "http://127.0.0.1:3000",
            },
        )
        assert new_local.status_code == 200
    finally:
        domain_workspace._set_env_and_setting("LOCAL_SESSION_TOKEN", old_local_token, old_local_token)

    old_cloud_secret = domain_workspace.cloud_secret
    new_cloud_secret = "qp010_new_cloud_service_secret_000000000000000001"
    try:
        assert cloud_admin_client.get("/api/settings/health").status_code == 200
        domain_workspace._set_env_and_setting(
            "INTERNAL_SERVICE_SECRET",
            new_cloud_secret,
            new_cloud_secret,
        )
        old_cloud = cloud_admin_client.get("/api/settings/health")
        assert old_cloud.status_code == 401
        assert _error_code(old_cloud) == "GATEWAY_REQUIRED"
        new_cloud = cloud_admin_client.get(
            "/api/settings/health",
            headers={"X-QuantPilot-Service-Secret": new_cloud_secret},
        )
        assert new_cloud.status_code == 200
    finally:
        domain_workspace._set_env_and_setting(
            "INTERNAL_SERVICE_SECRET",
            old_cloud_secret,
            old_cloud_secret,
        )


def test_qp010_healthz_returns_503_when_database_is_unavailable(
    domain_workspace,
    tmp_path,
):
    broken = domain_workspace.make_broken_db_client(
        tmp_path / "qp010_broken_health",
        runtime_mode="cloud",
    )
    response = broken.get("/healthz")
    assert response.status_code == 503
    assert response.json().get("status") == "DEGRADED"
    _write_json_report(
        "healthz_database_unavailable",
        {
            "path": "/healthz",
            "status_code": response.status_code,
            "body": response.json(),
        },
    )


def test_qp010_background_heartbeat_degrades_and_recovers_health(
    cloud_admin_client,
):
    import database
    from models.monitor import BackgroundJobRun

    with database.SessionLocal() as db:
        db.query(BackgroundJobRun).filter_by(job_name="monitor_cycle").delete()
        db.commit()

    baseline_resp = cloud_admin_client.get("/api/settings/health")
    assert baseline_resp.status_code == 200, baseline_resp.text[:500]
    baseline = baseline_resp.json()
    assert baseline["subsystems_v2"]["background_scan"]["status"] == "idle"
    assert baseline["status"] == "HEALTHY"

    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    old = now_naive - timedelta(hours=1)
    with database.SessionLocal() as db:
        db.add(
            BackgroundJobRun(
                job_name="monitor_cycle",
                status="RUNNING",
                stage="RUNNING",
                started_at=old,
                heartbeat_at=old,
            )
        )
        db.commit()

    stale_resp = cloud_admin_client.get("/api/settings/health")
    assert stale_resp.status_code == 200, stale_resp.text[:500]
    stale = stale_resp.json()
    assert stale["status"] == "DEGRADED"
    assert stale["subsystems_v2"]["background_scan"]["status"] == "stale"
    assert stale["subsystems_v2"]["background_scan"]["error"] == "HEARTBEAT_STALE"
    assert stale["subsystems_v2"]["background_scan"]["blocks_operations"] is False

    freshly_finished = datetime.now(timezone.utc).replace(tzinfo=None)
    with database.SessionLocal() as db:
        db.add(
            BackgroundJobRun(
                job_name="monitor_cycle",
                status="OK",
                stage="COMPLETED",
                started_at=freshly_finished,
                heartbeat_at=freshly_finished,
                finished_at=freshly_finished,
                duration_ms=1.0,
            )
        )
        db.commit()

    recovered_resp = cloud_admin_client.get("/api/settings/health")
    assert recovered_resp.status_code == 200, recovered_resp.text[:500]
    recovered = recovered_resp.json()
    assert recovered["subsystems_v2"]["background_scan"]["status"] == "healthy"
    assert recovered["subsystems_v2"]["background_scan"]["error"] is None
    assert recovered["status"] == "HEALTHY"

    assert cloud_admin_client.get("/api/trading/accounts").status_code == 200
    accounts = cloud_admin_client.get("/api/trading/accounts").json().get("accounts") or []
    assert not any(str(item.get("environment") or "").upper() == "LIVE" for item in accounts)

    with database.SessionLocal() as db:
        from models.trading import ExecutionOrder

        execution_order_count = db.query(ExecutionOrder).count()
        assert execution_order_count == 0

    def health_slice(payload: Dict[str, Any]) -> Dict[str, Any]:
        background = payload["subsystems_v2"]["background_scan"]
        return {
            "status": payload["status"],
            "checked_at": payload.get("checked_at"),
            "database_connected": payload.get("database_connected"),
            "background_scan": {
                "status": background.get("status"),
                "error": background.get("error"),
                "blocks_operations": background.get("blocks_operations"),
                "freshness_seconds": background.get("freshness_seconds"),
                "details": background.get("details"),
            },
        }

    _write_json_report(
        "health_heartbeat_lifecycle",
        {
            "baseline": health_slice(baseline),
            "stale": health_slice(stale),
            "recovered": health_slice(recovered),
            "broker_accounts": accounts,
            "live_broker_account_count": sum(
                1
                for item in accounts
                if str(item.get("environment") or "").upper() == "LIVE"
            ),
            "execution_order_count": execution_order_count,
        },
    )
