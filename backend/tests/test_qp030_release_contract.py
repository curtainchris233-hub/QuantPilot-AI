from __future__ import annotations

import importlib.util
import hashlib
import json
import subprocess
import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "qp030_release_contract.py"
SPEC = importlib.util.spec_from_file_location("qp030_release_contract", SCRIPT)
assert SPEC and SPEC.loader
contract = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = contract
SPEC.loader.exec_module(contract)

EVIDENCE_SPEC = importlib.util.spec_from_file_location(
    "qp034_evidence",
    ROOT / "scripts" / "qp034_evidence.py",
)
assert EVIDENCE_SPEC and EVIDENCE_SPEC.loader
evidence_binding = importlib.util.module_from_spec(EVIDENCE_SPEC)
sys.modules[EVIDENCE_SPEC.name] = evidence_binding
EVIDENCE_SPEC.loader.exec_module(evidence_binding)


RELEASE_COMMIT = "a" * 40
SOURCE_DIGEST = "b" * 64
QP034_SOURCE_DIGEST = "c" * 64
NONCE = "0123456789abcdef0123456789abcdef"
_DEFAULT_APPROVAL = object()


@pytest.fixture(autouse=True)
def _clear_admin_session_cookie(monkeypatch):
    monkeypatch.delenv(contract.ADMIN_SESSION_COOKIE_ENV, raising=False)


def _identity(
    *,
    started_at: str = "2026-12-05T00:00:00+00:00",
    captured_at: str = "2026-12-05T00:00:01+00:00",
) -> dict[str, str]:
    return {
        "release_commit": RELEASE_COMMIT,
        "deployment_id": "dpl_newwww123",
        "engine_deployment_id": "dpl_newengine123",
        "previous_deployment_id": "dpl_oldwww123",
        "previous_engine_deployment_id": "dpl_oldengine123",
        "nonce": NONCE,
        "source_digest": SOURCE_DIGEST,
        "capture_started_at_utc": started_at,
        "captured_at_utc": captured_at,
    }


def _admin_responses(
    *,
    status: int = 200,
    authenticated: bool = True,
    checked_at: str = "2026-12-05T00:00:00.500000+00:00",
) -> list[dict]:
    prefixes = {
        "private_watchlist": "admin.watchlist.",
        "private_watchlist_groups": "admin.watchlist.group",
        "private_watchlist_import_history": "admin.watchlist_import.",
        "private_trading_portfolio": "admin.trading_portfolio.",
        "private_daily_report_history": "admin.daily_reports.",
        "private_research_daily_brief": "admin.research_daily_brief.",
    }
    metric_names = sorted(_admin_metrics())
    return [
        {
            "resource": resource,
            "path": path,
            "http_status": status,
            "authenticated": authenticated,
            "checked_at_utc": checked_at,
            "body": None,
            "body_schema_verified": bool(authenticated and status == 200),
            "admin_metric_names": (
                [
                    name
                    for name in metric_names
                    if name.startswith(prefixes[resource])
                ]
                if authenticated and status == 200
                else []
            ),
        }
        for resource, path, _, _ in contract.ADMIN_RESOURCES
    ]


def _admin_metrics() -> dict[str, int]:
    return {
        "admin.watchlist.count": 12,
        "admin.watchlist.items_count": 12,
        "admin.watchlist.persisted": 1,
        "admin.watchlist.group_count": 2,
        "admin.watchlist.group.g_alpha.count": 6,
        "admin.watchlist.group.g_beta.count": 6,
        "admin.watchlist.group_member_total": 12,
        "admin.watchlist_import.count": 1,
        "admin.watchlist_import.runs_count": 1,
        "admin.watchlist_import.limit": 1,
        "admin.watchlist_import.total_recorded": 1,
        "admin.watchlist_import.max_recorded": 100,
        "admin.trading_portfolio.accounts_count": 1,
        "admin.trading_portfolio.pending_confirm_count": 0,
        "admin.trading_portfolio.positions_list_count": 2,
        "admin.trading_portfolio.accounts_list_count": 1,
        "admin.daily_reports.total": 4,
        "admin.daily_reports.limit": 1,
        "admin.daily_reports.offset": 0,
        "admin.daily_reports.items_count": 1,
        "admin.research_daily_brief.available": 1,
        "admin.research_daily_brief.l1_count": 1,
        "admin.research_daily_brief.l2_count": 2,
        "admin.research_daily_brief.l3_count": 3,
        "admin.research_daily_brief.deliveries_count": 1,
    }


def _releasable_snapshot(
    *,
    started_at: str = "2026-12-05T00:00:00+00:00",
    captured_at: str = "2026-12-05T00:00:01+00:00",
) -> dict:
    snapshot = _snapshot()
    snapshot["captured_at_utc"] = captured_at
    snapshot["release_identity"] = _identity(
        started_at=started_at,
        captured_at=captured_at,
    )
    snapshot["admin_session_used"] = True
    snapshot["health_probe_authenticated"] = True
    snapshot["verification_scope"] = "ADMIN"
    checked_at = (
        datetime.fromisoformat(started_at) + timedelta(milliseconds=500)
    ).isoformat()
    snapshot["responses"] = _admin_responses(
        status=200,
        authenticated=True,
        checked_at=checked_at,
    )
    snapshot["metrics"].update(_admin_metrics())
    return snapshot


def _snapshot(*, unverified=None):
    return {
        "schema_version": 1,
        "task": "QP-030",
        "captured_at_utc": "2026-12-05T00:00:00+00:00",
        "base_url": "https://quantpilot-ai-rust.vercel.app",
        "status": "CAPTURED",
        "metrics": {
            "public_sample.total": 32,
            "public_sample.group_count": 6,
            "public_sample.group.public-core.count": 10,
            "public_sample.group.public-megacap.count": 5,
            "public_sample.group.public-etf.count": 6,
            "public_sample.group.public-cn.count": 5,
            "public_sample.group.public-hk.count": 4,
            "public_sample.group.public-crypto.count": 2,
            "public_sample.group_member_total": 32,
            "coverage.catalog_count": 721,
            "coverage.source_identity_count": 0,
            "coverage.additional_catalog_count": 721,
            "coverage.items_included": 0,
            "coverage.quote_requests_issued": 0,
            "coverage.levels.A.numerator": 721,
            "coverage.levels.A.denominator": 721,
            "coverage.levels.B.numerator": 135,
            "coverage.levels.B.denominator": 721,
            "coverage.levels.C.numerator": 127,
            "coverage.levels.C.denominator": 721,
            "coverage.levels.D.numerator": 124,
            "coverage.levels.D.denominator": 721,
            "coverage.by_market.US.catalog_count": 697,
            "coverage.by_market.US.levels.A.numerator": 697,
            "coverage.exclusions.B.QUOTE_SNAPSHOT_MISSING": 586,
            "daily_brief.available": 1,
            "daily_brief.consensus_pick_count": 5,
            "daily_brief.fleet_summary.running_count": 16,
            "history.scope_total_count": 167,
            "history.revoked_count": 0,
            "simulation.fleet_count": 16,
            "simulation.running_count": 16,
            "simulation.total_virtual_trades": 154,
            "simulation.filled_orders_count": 154,
            "simulation.guardian_alert_count": 0,
            "deployments.count": 16,
            "deployments.running_count": 16,
            "deployments.guardian_alert_count": 0,
            "ledger.deployment_id": 14,
            "ledger.total_virtual_trades": 31,
            "ledger.orders_count": 31,
            "ledger.filled_orders_count": 31,
            "ledger.equity_curve_count": 42,
            "ledger.signals_count": 31,
            "health.database_connected": 1,
            "health.subsystem_count": 9,
            "subsystems.auth.bad": 0,
            "subsystems.data_feeds.bad": 0,
            "subsystems.background_scan.bad": 0,
            "subsystems.bad_count": 0,
            "subsystems.blocking_count": 0,
        },
        "unverified": unverified or [],
        "required_failures": [],
    }


def _coverage_body(*, items_included=False, quote_requests_issued=0):
    return {
        "catalog_count": 721,
        "source_identity_count": 0,
        "additional_catalog_count": 721,
        "items_included": items_included,
        "quote_requests_issued": quote_requests_issued,
        "levels": {
            level: {
                "numerator": 0,
                "denominator": 0,
                "eligible_numerator": 0,
                "eligible_denominator": 0,
                "source_numerator": 0,
                "source_denominator": 0,
            }
            for level in ("A", "B", "C", "D")
        },
        "by_market": {},
    }


def _qp034_passing_payload(
    *,
    binding_commit: str = RELEASE_COMMIT,
    source_digest: str = QP034_SOURCE_DIGEST,
) -> dict:
    markets = sorted(contract.QP034_REQUIRED_MARKETS)
    samples = [
        {
            "market": market,
            "status": "OK",
            "source_authorization": "AUTHORIZED",
            "acceptance_status": "TECHNICAL_PASS_SOURCE_AUTHORIZED",
            "input_bars": 480,
            "aggregated_bars": 120,
        }
        for market in markets
    ]
    return {
        "schema_version": contract.QP034_EVIDENCE_SCHEMA_VERSION,
        "task": "QP-034",
        "generated_at_utc": "2026-12-05T01:00:00+00:00",
        "binding": {
            "schema_version": contract.QP034_BINDING_SCHEMA_VERSION,
            "task": "QP-034",
            "release_commit": binding_commit,
            "source_digest": source_digest,
            "source_paths": list(contract.QP034_SOURCE_PATHS),
            "source_files_clean": True,
            "generated_at_utc": "2026-12-05T00:59:00+00:00",
        },
        "results": {
            "daily_matrix": {
                "target_days": 600,
                "selected_symbols": 40,
                "minimum_requirement_pass": True,
                "rows_by_source_authorization": {"AUTHORIZED": 600},
                "rows_by_market": {
                    market: 150 for market in markets
                },
                "ohlcv_shape_pass_rows": 600,
                "ohlcv_shape_fail_rows": 0,
                "ohlcv_matrix_pass": True,
                "strict_validation_rejection_count": 0,
                "strict_validation_rejection_codes": [],
                "volume_unit_verification_counts": {
                    "VERIFIED_BY_RAW_PROVIDER_VOLUME": 600
                },
                "volume_unit_verified_rows": 600,
                "volume_unit_unverified_rows": 0,
                "volume_unit_quarantined_rows": 0,
                "volume_unit_matrix_pass": True,
                "formal_acceptance": "PASS",
            },
            "four_hour": {
                "status": "OK",
                "four_market_rows_present": True,
                "technical_results": {
                    market: {
                        "status": "OK",
                        "source_authorization": "AUTHORIZED",
                        "input_bars": 480,
                        "aggregated_bars": 120,
                    }
                    for market in markets
                },
                "samples": samples,
                "formal_acceptance": "PASS",
                "errors": [],
            },
            "volume_units": {
                "status": "PASS",
                "acceptance_status": "TECHNICAL_PASS_SOURCE_AUTHORIZED",
                "unit_classes_observed": ["base_unit", "lot", "share"],
                "case_count": 6,
                "direct_verification_count": 6,
                "status_counts": {"PASS": 6, "FAIL": 0},
                "source_authorization_counts": {"AUTHORIZED": 6},
                "errors": [],
            },
            "adjustments": {
                "status": "PASS",
                "acceptance_status": "TECHNICAL_PASS_SOURCE_AUTHORIZED",
                "case_count": 3,
                "status_counts": {"PASS": 3, "FAIL": 0},
                "source_authorization_counts": {"AUTHORIZED": 3},
                "category_results": {
                    "split": True,
                    "dividend": True,
                    "etf_share_conversion": True,
                },
                "errors": [],
            },
            "backtest_rejections": {
                "status": "PASS",
                "case_count": 6,
                "control_passed": True,
                "rejected_case_count": 5,
                "cases": [
                    {
                        "case": "valid_control" if index == 0 else f"invalid_{index}",
                        "passed": index == 0,
                        "rejection_codes": [] if index == 0 else ["INVALID_BAR"],
                    }
                    for index in range(6)
                ],
            },
            "market_clocks": {
                "status": "PASS",
                "scenario_count": 10,
                "passed_count": 10,
                "failed_count": 0,
            },
        },
        "acceptance_boundary": {"formal_qp034_acceptance": "PASS"},
    }


def _ensure_git_repository(repo_root: Path) -> None:
    if (repo_root / ".git").exists():
        return
    subprocess.run(
        ["git", "-C", str(repo_root), "init", "-q"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo_root), "config", "user.name", "QP Fixture"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo_root), "config", "user.email", "qp@example.invalid"],
        check=True,
    )


def _git_head(repo_root: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _write_source_files(repo_root: Path) -> None:
    for relative_path in contract.QP034_SOURCE_PATHS:
        source_path = repo_root / relative_path
        source_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.write_text(
            f"fixture source: {relative_path}\n",
            encoding="utf-8",
        )


def _track_evidence_tree(monkeypatch, repo_root: Path) -> None:
    _write_source_files(repo_root)
    _ensure_git_repository(repo_root)
    subprocess.run(
        ["git", "-C", str(repo_root), "add", "."],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repo_root),
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "fixture evidence",
        ],
        check=True,
    )


def _write_qp034_evidence_tree(
    tmp_path: Path,
    payload: dict,
    *,
    approval: dict | str | None | object = _DEFAULT_APPROVAL,
    bind_source_digest: bool = True,
    bind_release_commit: bool = True,
) -> Path:
    _write_source_files(tmp_path)
    _ensure_git_repository(tmp_path)
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "add",
            *contract.QP034_SOURCE_PATHS,
        ],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "fixture source",
        ],
        check=True,
    )
    source_commit = _git_head(tmp_path)
    if bind_release_commit:
        payload["binding"]["release_commit"] = source_commit
    if bind_source_digest:
        payload["binding"]["source_digest"] = (
            evidence_binding.source_digest_from_git_commit(
                tmp_path,
                payload["binding"]["release_commit"],
            )
        )
    evidence_dir = tmp_path / "evidence"
    evidence_dir.mkdir()
    evidence_path = evidence_dir / "audit-summary.json"
    evidence_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (evidence_dir / "README.md").write_text(
        "# QP-034 evidence\n",
        encoding="utf-8",
    )
    if approval is _DEFAULT_APPROVAL:
        approval = {
            "task": "QP-034",
            "approved": True,
            "approver": "fixture-release-reviewer",
            "approved_at_utc": "2026-12-05T01:00:00+00:00",
            "release_commit": payload["binding"]["release_commit"],
            "source_digest": payload["binding"]["source_digest"],
            "evidence_sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
            "scope": sorted(contract.QP034_APPROVAL_SCOPE),
        }
    if approval is not None:
        approval_text = (
            approval
            if isinstance(approval, str)
            else json.dumps(approval, ensure_ascii=False, indent=2) + "\n"
        )
        (evidence_dir / "approval.json").write_text(
            approval_text,
            encoding="utf-8",
        )
    manifest_lines = []
    for path in sorted(evidence_dir.iterdir()):
        if not path.is_file() or path.name == contract.QP034_SHA256SUMS_NAME:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_lines.append(f"{digest}  {path.name}")
    (evidence_dir / contract.QP034_SHA256SUMS_NAME).write_text(
        "\n".join(manifest_lines) + "\n",
        encoding="utf-8",
    )
    return evidence_path


def _health_payload(
    *,
    status: str = "HEALTHY",
    verification_state: str = "VERIFIED",
    probe_mode: str = "live",
    health_source: str = "live_probe",
    subsystem_status: str = "healthy",
) -> dict:
    return {
        "status": status,
        "verification_state": verification_state,
        "probe_mode": probe_mode,
        "health_source": health_source,
        "database_connected": True,
        "subsystems_v2": {
            key: {
                "status": subsystem_status,
                "blocks_operations": False,
            }
            for key in contract.EXPECTED_SUBSYSTEMS
        },
    }


def test_qp034_source_binding_digest_covers_every_declared_file(tmp_path):
    assert {
        "scripts/qp030_release_contract.py",
        "scripts/qp034_redact_evidence.py",
        "scripts/deploy_vercel.sh",
        "backend/tests/test_qp030_release_contract.py",
        "backend/tests/test_qp_data_gateway_core.py",
        "backend/tests/test_qp034_evidence_redaction.py",
        "backend/tests/test_qp034_market_data_quality.py",
    } <= set(evidence_binding.SOURCE_PATHS)
    for relative_path in evidence_binding.SOURCE_PATHS:
        path = tmp_path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"content:{relative_path}\n", encoding="utf-8")

    first = evidence_binding.source_digest_from_worktree(tmp_path)
    second = evidence_binding.source_digest_from_worktree(tmp_path)
    assert first == second
    assert len(first) == 64

    changed_path = tmp_path / evidence_binding.SOURCE_PATHS[-1]
    changed_path.write_text("changed\n", encoding="utf-8")
    assert evidence_binding.source_digest_from_worktree(tmp_path) != first

    binding = evidence_binding.build_worktree_binding(
        tmp_path,
        release_commit=RELEASE_COMMIT,
        generated_at_utc="2026-12-05T00:00:00+00:00",
    )
    assert binding["task"] == "QP-034"
    assert binding["release_commit"] == RELEASE_COMMIT
    assert binding["source_paths"] == list(evidence_binding.SOURCE_PATHS)
    assert binding["source_digest"] == evidence_binding.source_digest_from_worktree(
        tmp_path
    )


def test_coverage_must_not_include_items_or_request_quotes():
    metrics = {}
    failures = []
    contract._extract_coverage(
        _coverage_body(items_included=True, quote_requests_issued=1),
        metrics,
        failures,
    )

    assert "coverage: items_included must be false" in failures
    assert "coverage: quote_requests_issued must be 0" in failures
    assert metrics["coverage.items_included"] == 1
    assert metrics["coverage.quote_requests_issued"] == 1


def test_compare_rejects_unsafe_coverage_flags():
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"]["coverage.quote_requests_issued"] = 1

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert any(
        "coverage: quote_requests_issued must be 0" in failure
        for failure in report["failures"]
    )


def test_capture_redacts_every_response_payload(monkeypatch):
    def fake_fetch(base_url, path, timeout, request_headers=None):
        return {
            "http_status": 200,
            "body": {"private": "must-not-enter-evidence"},
            "text_excerpt": "must-not-enter-evidence",
            "headers": {},
            "error": None,
            "authenticated": bool(request_headers),
        }

    monkeypatch.setattr(contract, "_fetch_json", fake_fetch)
    snapshot = contract.capture_snapshot("https://example.test", None, "test")
    assert len(snapshot["responses"]) >= 13
    assert all(item["body"] is None for item in snapshot["responses"])
    assert all(item["text_excerpt"] is None for item in snapshot["responses"])
    assert all(item["redacted"] is True for item in snapshot["responses"])
    assert snapshot["status"] == "BLOCKED"


def test_capture_sends_admin_cookie_to_admin_resources_and_health_probe(
    monkeypatch,
):
    monkeypatch.setenv(
        contract.ADMIN_SESSION_COOKIE_ENV,
        "better-auth.session_token=test-session",
    )
    calls = []

    def fake_fetch(base_url, path, timeout, request_headers=None):
        calls.append((path, dict(request_headers or {})))
        return {
            "http_status": 403,
            "body": {"detail": {"code": "ADMIN_ROLE_REQUIRED"}},
            "text_excerpt": None,
            "headers": {},
            "error": None,
            "authenticated": bool(request_headers),
            "checked_at_utc": "2026-12-05T00:00:00.500000+00:00",
        }

    monkeypatch.setattr(contract, "_fetch_json", fake_fetch)
    snapshot = contract.capture_snapshot(
        "https://example.test",
        None,
        "cookie-routing",
        release_commit=RELEASE_COMMIT,
        deployment_id="dpl_newwww123",
        engine_deployment_id="dpl_newengine123",
        previous_deployment_id="dpl_oldwww123",
        previous_engine_deployment_id="dpl_oldengine123",
        nonce=NONCE,
        source_digest=SOURCE_DIGEST,
    )

    admin_paths = {entry[1] for entry in contract.ADMIN_RESOURCES}
    for path, headers in calls:
        if path in admin_paths or path == "/api/settings/health":
            assert headers == {
                "Cookie": "better-auth.session_token=test-session"
            }
        else:
            assert headers == {}
    assert snapshot["admin_session_used"] is True
    assert snapshot["health_probe_authenticated"] is True
    assert snapshot["status"] == "BLOCKED"


def test_capture_without_cookie_uses_public_health_and_records_public_scope(
    monkeypatch,
):
    calls = []

    def fake_fetch(base_url, path, timeout, request_headers=None):
        calls.append((path, dict(request_headers or {})))
        return {
            "http_status": 403,
            "body": {"detail": {"code": "ADMIN_ROLE_REQUIRED"}},
            "text_excerpt": None,
            "headers": {},
            "error": None,
            "authenticated": False,
            "checked_at_utc": "2026-12-05T00:00:00.500000+00:00",
        }

    monkeypatch.setattr(contract, "_fetch_json", fake_fetch)
    snapshot = contract.capture_snapshot(
        "https://example.test",
        None,
        "public-contract",
        release_commit=RELEASE_COMMIT,
        deployment_id="dpl_newwww123",
        engine_deployment_id="dpl_newengine123",
        previous_deployment_id="dpl_oldwww123",
        previous_engine_deployment_id="dpl_oldengine123",
        nonce=NONCE,
        source_digest=SOURCE_DIGEST,
    )

    assert calls
    assert all(headers == {} for _path, headers in calls)
    assert any(path == "/api/settings/health" for path, _headers in calls)
    assert snapshot["admin_session_used"] is False
    assert snapshot["health_probe_authenticated"] is False
    assert snapshot["verification_scope"] == "PUBLIC_ONLY"


def test_cold_cache_health_is_unverified_and_cannot_pass_release_gate():
    before = _health_payload(
        status="UNKNOWN",
        verification_state="UNVERIFIED",
        probe_mode="unavailable",
        health_source="none",
        subsystem_status="unknown",
    )
    after = deepcopy(before)

    failures = contract.health_pair_failures(before, after)

    assert any(
        "UNKNOWN/UNVERIFIED cold-cache observation cannot pass" in failure
        for failure in failures
    )


def test_cached_health_is_not_a_real_administrator_probe():
    body = _health_payload(
        verification_state="CACHED",
        probe_mode="cached",
        health_source="last_authenticated_probe",
    )

    observation = contract._health_observation(body)

    assert observation["verified"] is False
    assert "not a verified live administrator probe" in observation["reason"]


def test_health_gate_accepts_only_a_live_verified_observation():
    before = _health_payload()
    after = deepcopy(before)

    failures = contract.health_pair_failures(before, after)

    assert failures == []


def test_health_gate_rejects_unknown_subsystem_even_if_overall_is_healthy():
    before = _health_payload()
    before["subsystems_v2"]["database"]["status"] = "UNKNOWN"
    after = deepcopy(before)

    failures = contract.health_pair_failures(before, after)

    assert any(
        "UNKNOWN/UNVERIFIED subsystem observations cannot pass" in failure
        for failure in failures
    )


def test_matching_snapshots_pass():
    before = _snapshot()
    after = deepcopy(before)

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 0
    assert report["status"] == "PASS"
    assert report["qp030_complete"] is True
    assert report["failures"] == []


def test_any_count_decline_fails(monkeypatch):
    monkeypatch.delenv("QP_PRIVACY_CATALOG_RESET_APPROVED", raising=False)
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"]["public_sample.total"] = 31

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert report["status"] == "FAIL"
    assert any("public_sample.total" in failure for failure in report["failures"])


def test_catalog_reset_without_approval_fails(monkeypatch):
    monkeypatch.delenv("QP_PRIVACY_CATALOG_RESET_APPROVED", raising=False)
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"].update(
        {
            "coverage.catalog_count": 32,
            "coverage.levels.A.numerator": 32,
            "coverage.levels.A.denominator": 32,
        }
    )

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert report["privacy_reset_exception"]["used"] is False
    assert any("coverage.catalog_count" in failure for failure in report["failures"])


def test_new_bad_subsystem_fails_even_with_privacy_reset(monkeypatch):
    monkeypatch.setenv("QP_PRIVACY_CATALOG_RESET_APPROVED", "1")
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"].update(
        {
            "coverage.catalog_count": 32,
            "coverage.levels.A.numerator": 32,
            "coverage.levels.A.denominator": 32,
        }
    )
    after["metrics"]["subsystems.data_feeds.bad"] = 1
    after["metrics"]["subsystems.bad_count"] = 1

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert report["privacy_reset_exception"]["used"] is True
    assert any("subsystems.data_feeds.bad" in failure for failure in report["failures"])


def test_admin_only_source_is_partial_not_pass():
    unverified = [
        {
            "resource": "private_watchlist",
            "endpoint": "/api/workbench/watchlist",
            "fields": "总自选与自选明细",
            "http_status": 403,
            "code": "ADMIN_ROLE_REQUIRED",
            "reason": "需要管理员权限，匿名读取返回 HTTP 403（ADMIN_ROLE_REQUIRED）",
        }
    ]
    before = _snapshot(unverified=unverified)
    after = deepcopy(before)

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 2
    assert report["status"] == "PARTIAL"
    assert report["qp030_complete"] is False
    assert report["summary"]["unverified_count"] == 1


def test_cold_cache_health_keeps_qp030_partial():
    unverified = [
        {
            "resource": "health",
            "endpoint": "/api/settings/health",
            "fields": "总体健康与九子系统观测",
            "code": "UNKNOWN",
            "reason": "public cold cache is not a verified administrator probe",
        }
    ]
    before = _snapshot(unverified=unverified)
    after = deepcopy(before)

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 2
    assert report["status"] == "PARTIAL"
    assert report["qp030_complete"] is False
    assert report["summary"]["unverified_count"] == 1


def test_admin_only_source_remains_partial_with_required_identity():
    before = _snapshot(unverified=[{"resource": "private_watchlist"}])
    before["captured_at_utc"] = "2026-12-05T00:00:01+00:00"
    before["release_identity"] = _identity()
    before["admin_session_used"] = False
    before["responses"] = _admin_responses(
        status=403,
        authenticated=False,
        checked_at="2026-12-05T00:00:00.500000+00:00",
    )
    after = deepcopy(before)
    after_started = "2026-12-05T00:01:00+00:00"
    after_captured = "2026-12-05T00:01:01+00:00"
    after["captured_at_utc"] = after_captured
    after["release_identity"] = _identity(
        started_at=after_started,
        captured_at=after_captured,
    )
    after["responses"] = _admin_responses(
        status=403,
        authenticated=False,
        checked_at="2026-12-05T00:01:00.500000+00:00",
    )

    report, exit_code = contract.compare_snapshots(
        before,
        after,
        require_identity=True,
        expected_commit=RELEASE_COMMIT,
        expected_source_digest=SOURCE_DIGEST,
        expected_base_url="https://quantpilot-ai-rust.vercel.app",
    )

    assert exit_code == 2
    assert report["status"] == "PARTIAL"
    assert report["qp030_complete"] is False


def test_snapshot_gate_accepts_complete_authenticated_snapshot():
    snapshot = _releasable_snapshot()

    failures = contract.snapshot_admission_failures(
        snapshot,
        expected_commit=RELEASE_COMMIT,
        expected_source_digest=SOURCE_DIGEST,
        expected_base_url="https://quantpilot-ai-rust.vercel.app",
    )

    assert failures == []


def test_snapshot_gate_requires_an_audit_for_every_admin_resource():
    snapshot = _releasable_snapshot()
    snapshot["responses"] = [
        response
        for response in snapshot["responses"]
        if response["resource"] != "private_daily_report_history"
    ]

    failures = contract.snapshot_admission_failures(
        snapshot,
        expected_commit=RELEASE_COMMIT,
        expected_source_digest=SOURCE_DIGEST,
        expected_base_url="https://quantpilot-ai-rust.vercel.app",
    )

    assert any(
        "missing admin response audits: private_daily_report_history" in item
        for item in failures
    )


def test_snapshot_gate_blocks_without_admin_session():
    snapshot = _snapshot(unverified=[{"resource": "private_watchlist"}])
    snapshot["captured_at_utc"] = "2026-12-05T00:00:01+00:00"
    snapshot["release_identity"] = _identity()
    snapshot["admin_session_used"] = False
    snapshot["responses"] = _admin_responses(
        status=403,
        authenticated=False,
        checked_at="2026-12-05T00:00:00.500000+00:00",
    )

    failures = contract.snapshot_admission_failures(
        snapshot,
        expected_commit=RELEASE_COMMIT,
        expected_source_digest=SOURCE_DIGEST,
        expected_base_url="https://quantpilot-ai-rust.vercel.app",
    )

    assert any(
        "authenticated administrator session" in item for item in failures
    )
    assert any("unverified" in item for item in failures)


def test_snapshot_gate_blocks_cold_cache_health_even_with_admin_resources():
    snapshot = _releasable_snapshot()
    snapshot["health_probe_authenticated"] = False
    snapshot["verification_scope"] = "PUBLIC_ONLY"
    snapshot["unverified"].append(
        {
            "resource": "health",
            "endpoint": "/api/settings/health",
            "code": "UNKNOWN",
            "reason": "public cold cache has not been verified by an administrator probe",
        }
    )

    failures = contract.snapshot_admission_failures(
        snapshot,
        expected_commit=RELEASE_COMMIT,
        expected_source_digest=SOURCE_DIGEST,
        expected_base_url="https://quantpilot-ai-rust.vercel.app",
    )

    assert any(
        "authenticated administrator live probe" in item
        for item in failures
    )
    assert any("cold-cache" in item for item in failures)
    assert any("verification_scope is not ADMIN" in item for item in failures)


def test_admin_session_cookie_is_never_replaced_by_a_service_header(
    monkeypatch,
):
    monkeypatch.delenv(contract.ADMIN_SESSION_COOKIE_ENV, raising=False)
    assert contract.admin_headers_from_environment() == {}

    monkeypatch.setenv(
        contract.ADMIN_SESSION_COOKIE_ENV,
        "better-auth.session_token=test-session",
    )
    assert contract.admin_headers_from_environment() == {
        "Cookie": "better-auth.session_token=test-session"
    }

    monkeypatch.setenv(contract.ADMIN_SESSION_COOKIE_ENV, "not-a-cookie")
    with pytest.raises(ValueError, match="valid Cookie header"):
        contract.admin_headers_from_environment()


def test_approved_privacy_reset_allows_only_catalog_derived_decline(monkeypatch):
    monkeypatch.setenv("QP_PRIVACY_CATALOG_RESET_APPROVED", "1")
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"].update(
        {
            "coverage.catalog_count": 32,
            "coverage.additional_catalog_count": 32,
            "coverage.levels.A.numerator": 32,
            "coverage.levels.A.denominator": 32,
            "coverage.levels.B.numerator": 12,
            "coverage.levels.B.denominator": 32,
            "coverage.levels.C.numerator": 8,
            "coverage.levels.C.denominator": 32,
            "coverage.levels.D.numerator": 7,
            "coverage.levels.D.denominator": 32,
            "coverage.by_market.US.catalog_count": 20,
            "coverage.by_market.US.levels.A.numerator": 20,
            "coverage.exclusions.C.HISTORY_BELOW_MIN_BARS": 4,
            "coverage.exclusions.C.HISTORY_UNAVAILABLE": 0,
        }
    )
    after["metrics"].pop("coverage.exclusions.B.QUOTE_SNAPSHOT_MISSING")

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 0
    assert report["status"] == "PASS"
    assert report["privacy_reset_exception"]["used"] is True
    assert report["privacy_reset_exception"]["message"] == (
        "privacy reset exception used: 721→32"
    )
    assert "coverage.catalog_count" in report["privacy_reset_exception"][
        "allowed_metric_declines"
    ]
    assert "public_sample.total" not in report["privacy_reset_exception"][
        "allowed_metric_declines"
    ]
    assert "coverage.exclusions.B.QUOTE_SNAPSHOT_MISSING" in report[
        "privacy_reset_exception"
    ]["allowed_metric_declines"]
    assert "coverage.exclusions.C.HISTORY_BELOW_MIN_BARS" in report[
        "privacy_reset_exception"
    ]["allowed_metric_declines"]


def test_privacy_reset_thresholds_and_other_declines_still_fail(monkeypatch):
    monkeypatch.setenv("QP_PRIVACY_CATALOG_RESET_APPROVED", "1")
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"].update(
        {
            "coverage.catalog_count": 31,
            "coverage.levels.A.numerator": 31,
            "coverage.levels.A.denominator": 31,
            "simulation.total_virtual_trades": 153,
        }
    )

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert report["privacy_reset_exception"]["used"] is False
    assert any("coverage.catalog_count" in failure for failure in report["failures"])
    assert any(
        "simulation.total_virtual_trades" in failure
        for failure in report["failures"]
    )

    before_720 = _snapshot()
    before_720["metrics"]["coverage.catalog_count"] = 720
    after_32 = deepcopy(before_720)
    after_32["metrics"]["coverage.catalog_count"] = 32
    report, exit_code = contract.compare_snapshots(before_720, after_32)
    assert exit_code == 1
    assert report["privacy_reset_exception"]["used"] is False

    before_private = _snapshot()
    after_private = deepcopy(before_private)
    after_private["metrics"].update(
        {
            "coverage.catalog_count": 32,
            "public_sample.total": 12,
            "public_sample.group_count": 2,
        }
    )
    report, exit_code = contract.compare_snapshots(before_private, after_private)
    assert exit_code == 1
    assert any(
        "public_sample.total" in failure for failure in report["failures"]
    )
    assert any(
        "public_sample.group_count" in failure for failure in report["failures"]
    )


def test_privacy_reset_does_not_allow_protected_metric_disappearance(monkeypatch):
    monkeypatch.setenv("QP_PRIVACY_CATALOG_RESET_APPROVED", "1")
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"].update(
        {
            "coverage.catalog_count": 32,
        }
    )
    after["metrics"].pop("coverage.source_identity_count")

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert report["privacy_reset_exception"]["used"] is True
    assert any(
        row["key"] == "coverage.source_identity_count"
        and row["status"] == "FAIL"
        and "disappeared" in row["failures"][0]
        for row in report["metrics"]
    )


def test_unapproved_privacy_reset_still_rejects_exclusion_changes(monkeypatch):
    monkeypatch.delenv("QP_PRIVACY_CATALOG_RESET_APPROVED", raising=False)
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"].update(
        {
            "coverage.catalog_count": 32,
            "coverage.exclusions.C.HISTORY_BELOW_MIN_BARS": 4,
        }
    )
    after["metrics"].pop("coverage.exclusions.B.QUOTE_SNAPSHOT_MISSING")

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert report["privacy_reset_exception"]["used"] is False
    assert any(
        "coverage.exclusions.B.QUOTE_SNAPSHOT_MISSING" in failure
        for failure in report["failures"]
    )
    assert any(
        "coverage.exclusions.C.HISTORY_BELOW_MIN_BARS" in failure
        for failure in report["failures"]
    )


@pytest.mark.parametrize(
    "entry",
    contract.ADMIN_RESOURCES,
    ids=[entry[0] for entry in contract.ADMIN_RESOURCES],
)
def test_every_anonymous_admin_resource_200_is_hard_failure(entry):
    failure, unverified = contract._admin_response_classification(
        entry,
        {
            "http_status": 200,
            "authenticated": False,
            "body": {"items": []},
        },
    )

    assert failure
    assert "ADMIN_RESOURCE_ANONYMOUSLY_READABLE" in failure
    assert unverified is None


def test_authenticated_admin_resource_200_passes():
    entry = contract.ADMIN_RESOURCES[0]
    failure, unverified = contract._admin_response_classification(
        entry,
        {
            "http_status": 200,
            "authenticated": True,
            "body": {"count": 1, "items": [{"symbol": "AAPL"}], "persisted": True},
        },
    )

    assert failure is None
    assert unverified is None


@pytest.mark.parametrize("body", [[], None, {}, {"items": []}, {"count": "1"}])
def test_authenticated_admin_resource_200_requires_valid_nonempty_body(body):
    failure, unverified = contract._admin_response_classification(
        contract.ADMIN_RESOURCES[0],
        {
            "http_status": 200,
            "authenticated": True,
            "body": body,
        },
    )

    assert failure
    assert (
        "ADMIN_RESOURCE_BODY_INVALID" in failure
        or "ADMIN_RESOURCE_BODY_UNVERIFIED" in failure
    )
    assert unverified is None


@pytest.mark.parametrize(
    "resource",
    [entry[0] for entry in contract.ADMIN_RESOURCES],
    ids=[entry[0] for entry in contract.ADMIN_RESOURCES],
)
def test_admin_payload_audit_rejects_empty_array(resource):
    failure, metrics = contract._admin_body_audit(resource, [])

    assert failure
    assert "must be a JSON object" in failure
    assert metrics == {}


def test_authenticated_admin_session_rejection_is_hard_failure():
    entry = contract.ADMIN_RESOURCES[0]
    failure, unverified = contract._admin_response_classification(
        entry,
        {
            "http_status": 403,
            "authenticated": True,
            "body": {"detail": {"code": "ADMIN_ROLE_REQUIRED"}},
        },
    )

    assert failure
    assert "ADMIN_SESSION_REJECTED" in failure
    assert unverified is None


def test_admin_resource_403_is_unverified_not_passed():
    entry = contract.ADMIN_RESOURCES[0]
    failure, unverified = contract._admin_response_classification(
        entry,
        {
            "http_status": 403,
            "body": {"detail": {"code": "ADMIN_ROLE_REQUIRED"}},
        },
    )

    assert failure is None
    assert unverified is not None
    assert unverified["code"] == "ADMIN_ROLE_REQUIRED"


def test_anonymous_200_in_any_admin_resource_blocks_comparison():
    before = _snapshot()
    before["captured_at_utc"] = "2026-12-05T00:00:01+00:00"
    before["release_identity"] = _identity()
    before["admin_session_used"] = False
    before["responses"] = _admin_responses(
        status=200,
        authenticated=False,
        checked_at="2026-12-05T00:00:00.500000+00:00",
    )
    after = deepcopy(before)
    after_started = "2026-12-05T00:01:00+00:00"
    after_captured = "2026-12-05T00:01:01+00:00"
    after["captured_at_utc"] = after_captured
    after["release_identity"] = _identity(
        started_at=after_started,
        captured_at=after_captured,
    )
    after["responses"] = _admin_responses(
        status=200,
        authenticated=False,
        checked_at="2026-12-05T00:01:00.500000+00:00",
    )

    report, exit_code = contract.compare_snapshots(
        before,
        after,
        require_identity=True,
        expected_commit=RELEASE_COMMIT,
        expected_source_digest=SOURCE_DIGEST,
        expected_base_url="https://quantpilot-ai-rust.vercel.app",
    )

    assert exit_code == 1
    assert report["status"] == "FAIL"
    assert report["summary"]["unverified_count"] == 0
    assert any(
        "ADMIN_RESOURCE_ANONYMOUSLY_READABLE" in failure
        for failure in report["failures"]
    )


def test_rejected_admin_cookie_is_a_hard_failure_not_partial():
    when = "2026-12-05T00:00:00.500000+00:00"
    failure, unverified = contract._admin_response_classification(
        contract.ADMIN_RESOURCES[0],
        {
            "http_status": 403,
            "authenticated": True,
            "checked_at_utc": when,
            "body": {"detail": {"code": "UNAUTHENTICATED"}},
        },
    )

    assert failure
    assert "ADMIN_SESSION_REJECTED" in failure
    assert unverified is None


def test_qp034_current_failure_blocks_release():
    gate = contract.load_qp034_gate(
        contract.QP034_EVIDENCE_PATH,
        release_commit="0123456789abcdef",
    )

    assert gate["release_allowed"] is False
    assert gate["status"] == "FAIL"
    assert gate["authorization_rows"].get("AUTHORIZED", 0) == 0
    assert gate["volume_unit_verification_counts"] == {
        "NOT_INDEPENDENTLY_VERIFIED": 777,
        "QUARANTINED": 20,
        "VERIFIED_BY_RAW_PROVIDER_VOLUME": 3,
    }
    assert gate["daily_formal_acceptance"] == "BLOCKED_SOURCE_AUTHORIZATION"
    assert gate["four_hour_formal_acceptance"] == "BLOCKED_SOURCE_AUTHORIZATION"
    assert any("authorized_rows_minimum" in item for item in gate["failures"])
    assert any("volume_unit_matrix" in item for item in gate["failures"])
    assert any("four_hour_formal_acceptance" in item for item in gate["failures"])
    assert not any("approval" in item.lower() for item in gate["failures"])


def test_qp034_gate_accepts_a_clean_payload_bound_to_the_release(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)
    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is True
    assert gate["status"] == "PASS"
    assert gate["checks"]["release_commit_binding"] is True
    assert gate["checks"]["source_digest_binding"] is True
    assert "unsigned repository record" in gate["residual_risks"][0]


def test_qp034_gate_rejects_a_forged_source_digest(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest="e" * 64,
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["source_digest_binding"] is False
    assert gate["computed_source_digest"] != "e" * 64
    assert any(
        "source_digest does not match the declared source files" in item
        for item in gate["failures"]
    )


def test_qp034_gate_rejects_zero_sample_four_hour_claims(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    for market_result in payload["results"]["four_hour"]["technical_results"].values():
        market_result["aggregated_bars"] = 0
        market_result["input_bars"] = 0
    for sample in payload["results"]["four_hour"]["samples"]:
        sample["aggregated_bars"] = 0
        sample["input_bars"] = 0
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["four_hour_markets_complete"] is False
    assert gate["checks"]["four_hour_samples_complete"] is False


def test_qp034_gate_rejects_four_hour_without_enough_hourly_inputs(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    for market_result in payload["results"]["four_hour"]["technical_results"].values():
        market_result["aggregated_bars"] = 4
        market_result["input_bars"] = 4
    for sample in payload["results"]["four_hour"]["samples"]:
        sample["aggregated_bars"] = 4
        sample["input_bars"] = 4
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["four_hour_markets_complete"] is False
    assert gate["checks"]["four_hour_samples_complete"] is False


def test_qp034_gate_rejects_hidden_daily_validation_rejections(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    payload["results"]["daily_matrix"]["strict_validation_rejection_count"] = 1
    payload["results"]["daily_matrix"]["strict_validation_rejection_codes"] = [
        "FUTURE_BAR"
    ]
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["ohlcv_shape_matrix"] is False


def test_qp034_gate_rejects_quality_sections_marked_fail(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    payload["results"]["volume_units"]["status"] = "PARTIAL"
    payload["results"]["volume_units"]["acceptance_status"] = "TECHNICAL_FAIL"
    payload["results"]["adjustments"]["status"] = "FAIL"
    payload["results"]["market_clocks"]["status"] = "FAIL"
    payload["results"]["backtest_rejections"]["status"] = "FAIL"
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["volume_units_status"] is False
    assert gate["checks"]["volume_units_technical_pass"] is False
    assert gate["checks"]["adjustments_status"] is False
    assert gate["checks"]["market_clocks_complete"] is False
    assert gate["checks"]["backtest_rejections_complete"] is False


def test_qp034_gate_rejects_inconsistent_quality_counts(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    payload["results"]["volume_units"]["status_counts"]["FAIL"] = 1
    payload["results"]["volume_units"]["acceptance_status"] = (
        "TECHNICAL_PASS_BUT_BLOCKED"
    )
    payload["results"]["adjustments"]["status_counts"]["FAIL"] = 1
    payload["results"]["adjustments"]["category_results"]["split"] = "BLOCKED"
    payload["results"]["backtest_rejections"]["cases"] = [
        {
            "case": f"case_{index}",
            "passed": True,
            "rejection_codes": [],
        }
        for index in range(6)
    ]
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["volume_units_technical_pass"] is False
    assert gate["checks"]["adjustments_technical_pass"] is False
    assert gate["checks"]["backtest_rejections_complete"] is False


def test_qp034_gate_rejects_case_insensitive_duplicate_status_keys(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    payload["results"]["volume_units"]["status_counts"] = {
        "PASS": 6,
        "FAIL": 6,
        "fail": 0,
    }
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["volume_units_technical_pass"] is False
    assert any(
        "duplicates normalized key 'FAIL'" in item
        for item in gate["failures"]
    )


def test_qp034_gate_rejects_duplicate_four_hour_samples(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    payload["results"]["four_hour"]["samples"].append(
        dict(payload["results"]["four_hour"]["samples"][0])
    )
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["four_hour_samples_complete"] is False


def test_qp034_gate_rejects_omitted_quality_section(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    payload["results"].pop("market_clocks")
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["evidence_sections_present"] is False
    assert gate["checks"]["market_clocks_complete"] is False


def test_qp034_gate_rejects_placeholder_approval(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(
        tmp_path,
        payload,
        approval="x",
    )
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["approval_record_present"] is True
    assert gate["checks"]["approval_record_valid"] is False


def test_qp034_gate_rejects_approval_for_different_evidence(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    approval = {
        "task": "QP-034",
        "approved": True,
        "approver": "fixture-release-reviewer",
        "approved_at_utc": "2026-12-05T01:00:00+00:00",
        "release_commit": RELEASE_COMMIT,
        "source_digest": QP034_SOURCE_DIGEST,
        "evidence_sha256": "0" * 64,
        "scope": sorted(contract.QP034_APPROVAL_SCOPE),
    }
    evidence_path = _write_qp034_evidence_tree(
        tmp_path,
        payload,
        approval=approval,
    )
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["approval_record_valid"] is False
    assert any(
        "approval.evidence_sha256" in item for item in gate["failures"]
    )


def test_qp034_gate_rejects_dirty_evidence_or_audit_source(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)
    (tmp_path / contract.QP034_SOURCE_PATHS[0]).write_text(
        "uncommitted source change\n",
        encoding="utf-8",
    )
    (evidence_path.parent / "README.md").write_text(
        "# uncommitted evidence change\n",
        encoding="utf-8",
    )

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["evidence_tree_clean"] is False
    assert gate["checks"]["audited_source_tree_clean"] is False


def test_qp034_gate_accepts_an_audited_commit_that_is_an_ancestor(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)
    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is True
    assert gate["checks"]["release_commit_binding"] is True


def test_qp034_gate_rejects_release_commit_that_is_not_checked_out_head(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)
    audited_commit = str(payload["binding"]["release_commit"])
    assert audited_commit != _git_head(tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=audited_commit,
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["release_commit_binding"] is False
    assert any(
        "release_commit must equal the checked-out Git HEAD" in item
        for item in gate["failures"]
    )


def test_qp034_gate_rejects_an_unrelated_audited_commit(
    tmp_path,
    monkeypatch,
):
    unrelated_root = tmp_path / "unrelated"
    unrelated_root.mkdir()
    _ensure_git_repository(unrelated_root)
    subprocess.run(
        ["git", "-C", str(unrelated_root), "commit", "-q", "--allow-empty", "-m", "unrelated"],
        check=True,
    )
    unrelated_commit = _git_head(unrelated_root)
    payload = _qp034_passing_payload(binding_commit=unrelated_commit)
    evidence_path = _write_qp034_evidence_tree(
        tmp_path,
        payload,
        bind_release_commit=False,
        bind_source_digest=False,
    )
    payload["binding"]["source_digest"] = evidence_binding.source_digest_from_worktree(
        tmp_path
    )
    _track_evidence_tree(monkeypatch, tmp_path)
    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["release_commit_binding"] is False
    assert any("neither the current release commit" in item for item in gate["failures"])


def test_qp034_gate_rejects_a_nonexistent_release_commit(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)
    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=RELEASE_COMMIT,
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["release_commit_binding"] is False
    assert any(
        "does not resolve to a real Git commit object" in item
        for item in gate["failures"]
    )


def test_qp034_gate_rejects_dirty_or_foreign_source_binding(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    payload["binding"]["source_files_clean"] = False
    payload["binding"]["source_paths"] = ["scripts/other.py"]
    payload["binding"]["source_digest"] = "d" * 64
    evidence_path = _write_qp034_evidence_tree(
        tmp_path,
        payload,
        bind_source_digest=False,
    )
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["source_tree_clean"] is False
    assert gate["checks"]["source_digest_binding"] is False
    assert any("source_paths" in item for item in gate["failures"])


def test_qp034_gate_rejects_non_qp034_evidence(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    payload["schema_version"] = 1
    payload["task"] = "OTHER"
    payload["binding"]["task"] = "OTHER"
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["evidence_schema"] is False
    assert gate["checks"]["evidence_task"] is False
    assert gate["checks"]["binding_task"] is False


def test_qp034_gate_rejects_untracked_evidence(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["evidence_files_tracked"] is False
    assert any("not tracked by Git" in item for item in gate["failures"])


def test_qp034_gate_requires_a_fixed_approval_record(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(
        tmp_path,
        payload,
        approval=None,
    )
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["approval_record_present"] is False
    assert any("fixed approval record is missing" in item for item in gate["failures"])


def test_qp034_gate_rejects_a_modified_evidence_file(tmp_path, monkeypatch):
    payload = _qp034_passing_payload()
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)
    (evidence_path.parent / "README.md").write_text(
        "# Modified after approval\n",
        encoding="utf-8",
    )

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["sha256_manifest"] is False
    assert any("SHA256SUMS mismatch" in item for item in gate["failures"])


def test_qp034_gate_rejects_preliminary_or_regeneration_flags(
    tmp_path,
    monkeypatch,
):
    payload = _qp034_passing_payload()
    payload["preliminary"] = True
    payload["regeneration_required_after_commit"] = True
    payload["binding"]["preliminary"] = True
    payload["binding"]["regeneration_required_after_commit"] = True
    evidence_path = _write_qp034_evidence_tree(tmp_path, payload)
    _track_evidence_tree(monkeypatch, tmp_path)

    gate = contract.evaluate_qp034_evidence(
        payload,
        evidence_path=evidence_path,
        release_commit=_git_head(tmp_path),
        source_digest=str(payload["binding"]["source_digest"]),
        repo_root=tmp_path,
    )

    assert gate["release_allowed"] is False
    assert gate["checks"]["preliminary_flags_clear"] is False
    assert any("still preliminary or requires regeneration" in item for item in gate["failures"])
    assert any("preliminary_flags_clear failed" in item for item in gate["failures"])


def test_qp034_failure_blocks_otherwise_matching_snapshots():
    before = _snapshot()
    after = deepcopy(before)
    gate = {
        "release_allowed": False,
        "failures": ["QP-034: volume_unit_matrix failed"],
    }

    report, exit_code = contract.compare_snapshots(
        before,
        after,
        qp034_gate=gate,
    )

    assert exit_code == 1
    assert report["status"] == "FAIL"
    assert "QP-034: volume_unit_matrix failed" in report["failures"]


def test_privacy_reset_rejects_zeroed_coverage_layers(monkeypatch):
    monkeypatch.setenv("QP_PRIVACY_CATALOG_RESET_APPROVED", "1")
    before = _snapshot()
    after = deepcopy(before)
    after["metrics"].update(
        {
            "coverage.catalog_count": 32,
            "coverage.additional_catalog_count": 32,
        }
    )
    for level in ("A", "B", "C", "D"):
        after["metrics"][f"coverage.levels.{level}.numerator"] = 0
        after["metrics"][f"coverage.levels.{level}.denominator"] = 32

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert any(
        f"coverage level {level}" in failure
        for failure in report["failures"]
        for level in ("A", "B", "C", "D")
    )


def test_per_group_counts_detect_compensating_changes():
    before_metrics = {}
    after_metrics = {}
    failures = []
    before_body = {
        "watchlist_total": 12,
        "watchlist_groups": [
            {"group_id": "alpha", "count": 6},
            {"group_id": "beta", "count": 6},
        ],
    }
    after_body = {
        "watchlist_total": 12,
        "watchlist_groups": [
            {"group_id": "alpha", "count": 5},
            {"group_id": "beta", "count": 7},
        ],
    }
    contract._extract_public_universe_sample(before_body, before_metrics, failures)
    contract._extract_public_universe_sample(after_body, after_metrics, failures)
    assert not failures

    before = _snapshot()
    after = deepcopy(before)
    before["metrics"].update(before_metrics)
    after["metrics"].update(after_metrics)
    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert any(
        "public_sample.group.alpha.count" in failure
        for failure in report["failures"]
    )


def test_private_group_ids_counts_and_totals_are_all_checked():
    before_metrics = {}
    after_metrics = {}
    failures = []
    before_watchlist = {"count": 12, "items": [{} for _ in range(12)], "persisted": True}
    after_watchlist = deepcopy(before_watchlist)
    before_groups = {
        "count": 2,
        "groups": [
            {"id": "private-alpha", "count": 6, "symbols": [{"symbol": "A"}] * 6},
            {"id": "private-beta", "count": 6, "symbols": [{"symbol": "B"}] * 6},
        ],
    }
    after_groups = deepcopy(before_groups)
    contract._extract_private_watchlist(
        before_watchlist, before_metrics, failures
    )
    contract._extract_private_watchlist(
        after_watchlist, after_metrics, failures
    )
    contract._extract_private_watchlist_groups(
        before_groups, before_metrics, failures
    )
    contract._extract_private_watchlist_groups(
        after_groups, after_metrics, failures
    )
    assert failures == []
    assert all(
        "private-alpha" not in key and "private-beta" not in key
        for key in before_metrics
    )

    before = _snapshot()
    after = deepcopy(before)
    before["metrics"].update(before_metrics)
    after["metrics"].update(after_metrics)
    report, exit_code = contract.compare_snapshots(before, after)
    assert exit_code == 0

    after_groups["groups"][0]["count"] = 5
    after_groups["groups"][0]["symbols"] = [{"symbol": "A"}] * 5
    after_groups["groups"][1]["count"] = 7
    after_groups["groups"][1]["symbols"] = [{"symbol": "B"}] * 7
    after_metrics = {}
    failures = []
    contract._extract_private_watchlist(
        after_watchlist, after_metrics, failures
    )
    contract._extract_private_watchlist_groups(
        after_groups, after_metrics, failures
    )
    assert failures == []
    after["metrics"].update(after_metrics)

    report, exit_code = contract.compare_snapshots(before, after)
    assert exit_code == 1
    assert any(
        "admin.watchlist.group.g_" in failure
        for failure in report["failures"]
    )


def test_private_group_total_must_match_watchlist_total():
    metrics = dict(_admin_metrics())
    metrics["admin.watchlist.count"] = 12
    metrics["admin.watchlist.group_member_total"] = 11

    failures = contract._group_totals_failures(metrics, label="after")

    assert any(
        "does not equal admin.watchlist.count=12" in failure
        for failure in failures
    )


def test_group_declared_count_and_sum_must_match_the_ids():
    metrics = {
        "public_sample.total": 12,
        "public_sample.group_count": 3,
        "public_sample.group.alpha.count": 5,
        "public_sample.group.beta.count": 6,
        "public_sample.group_member_total": 12,
    }

    failures = contract._group_totals_failures(metrics, label="before")

    assert any("number of group ids (2)" in failure for failure in failures)
    assert any("sum of group counts (11)" in failure for failure in failures)


def test_group_id_replacement_fails_even_when_totals_match():
    before = _snapshot()
    before["metrics"].update(
        {
            "public_sample.total": 12,
            "public_sample.group_count": 2,
            "public_sample.group.alpha.count": 6,
            "public_sample.group.beta.count": 6,
            "public_sample.group_member_total": 12,
        }
    )
    before["metrics"].pop("public_sample.group.public-core.count", None)
    after = deepcopy(before)
    after["metrics"].pop("public_sample.group.beta.count")
    after["metrics"]["public_sample.group.gamma.count"] = 6

    report, exit_code = contract.compare_snapshots(before, after)

    assert exit_code == 1
    assert any(
        "public_sample.group.beta.count: disappeared" in failure
        for failure in report["failures"]
    )


def test_release_identity_must_be_new_and_shared():
    before = _releasable_snapshot()
    after = _releasable_snapshot(
        started_at="2026-12-05T00:01:00+00:00",
        captured_at="2026-12-05T00:01:01+00:00",
    )

    failures, identity = contract._identity_failures(
        before,
        after,
        required=True,
    )
    assert failures == []
    assert identity["after"]["deployment_id"] == "dpl_newwww123"

    after["release_identity"]["captured_at_utc"] = "2026-12-05T00:00:00+00:00"
    after["captured_at_utc"] = "2026-12-05T00:00:00+00:00"
    failures, _ = contract._identity_failures(
        before,
        after,
        required=True,
    )
    assert any("must be later" in failure for failure in failures)

    after = _releasable_snapshot(
        started_at="2026-12-05T00:01:00+00:00",
        captured_at="2026-12-05T00:01:01+00:00",
    )
    after["release_identity"]["deployment_id"] = "dpl_oldwww123"
    failures, _ = contract._identity_failures(
        before,
        after,
        required=True,
    )
    assert any("must differ from previous_deployment_id" in failure for failure in failures)

    after = _releasable_snapshot(
        started_at="2026-12-05T00:01:00+00:00",
        captured_at="2026-12-05T00:01:01+00:00",
    )
    after["release_identity"]["captured_at_utc"] = "2026-12-05T00:01:00+00:00"
    after["captured_at_utc"] = "2026-12-05T00:01:00+00:00"
    after["release_identity"]["deployment_id"] = "dpl_other123"
    failures, _ = contract._identity_failures(
        before,
        after,
        required=True,
    )
    assert any("deployment_id differs" in failure for failure in failures)

    report, exit_code = contract.compare_snapshots(
        before,
        after,
        require_identity=True,
        expected_commit="c" * 40,
    )
    assert exit_code == 1
    assert any(
        "does not match expected commit" in failure
        for failure in report["failures"]
    )


def test_identical_snapshot_copy_is_not_a_release_transition():
    before = _releasable_snapshot()
    after = deepcopy(before)

    report, exit_code = contract.compare_snapshots(
        before,
        after,
        require_identity=True,
        expected_commit=RELEASE_COMMIT,
        expected_source_digest=SOURCE_DIGEST,
        expected_base_url="https://quantpilot-ai-rust.vercel.app",
    )

    assert exit_code == 1
    assert any(
        "captured_at_utc must be later" in failure
        for failure in report["failures"]
    )


def test_snapshot_identity_rejects_url_source_engine_and_time_forgery():
    before = _releasable_snapshot()
    after = _releasable_snapshot(
        started_at="2026-12-05T00:01:00+00:00",
        captured_at="2026-12-05T00:01:01+00:00",
    )

    after["base_url"] = "https://attacker.example"
    after["release_identity"]["source_digest"] = "d" * 64
    after["release_identity"]["engine_deployment_id"] = "dpl_otherengine123"
    after["release_identity"]["nonce"] = "f" * 32
    failures, _ = contract._identity_failures(
        before,
        after,
        required=True,
    )
    assert any("base_url differs" in failure for failure in failures)
    assert any(
        "source_digest differs" in failure for failure in failures
    )
    assert any(
        "engine_deployment_id differs" in failure for failure in failures
    )
    assert any("nonce differs" in failure for failure in failures)

    missing_engine = _releasable_snapshot(
        started_at="2026-12-05T00:01:00+00:00",
        captured_at="2026-12-05T00:01:01+00:00",
    )
    missing_engine["release_identity"]["engine_deployment_id"] = ""
    failures = contract._snapshot_identity_failures(
        missing_engine, label="after"
    )
    assert any("engine_deployment_id is missing" in failure for failure in failures)

    reversed_time = _releasable_snapshot(
        started_at="2026-12-05T00:02:00+00:00",
        captured_at="2026-12-05T00:00:02+00:00",
    )
    failures = contract._snapshot_identity_failures(
        reversed_time, label="after"
    )
    assert any("precedes capture start" in failure for failure in failures)

    bad_audit_time = _releasable_snapshot()
    bad_audit_time["responses"][0]["checked_at_utc"] = "not-a-time"
    bad_audit_time["captured_at_utc"] = "not-a-time"
    failures = contract._snapshot_identity_failures(
        bad_audit_time, label="before"
    )
    assert any("invalid checked_at_utc" in failure for failure in failures)
    assert any(
        "captured_at_utc is not a timezone-aware" in failure
        for failure in failures
    )
