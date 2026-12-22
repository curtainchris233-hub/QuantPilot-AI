"""Milestone M1 Verification & Contract Suite (`v4.5` Manual v1.1: B01, B02, D02, D06, E01, E02).

Covers acceptance scenarios A02, A04, A05, A12, A34, A37, A39 and hazards HZ-01, HZ-02, HZ-03, HZ-09, HZ-10.
"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from typing import Any, Dict

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import config as config_mod
from config import (
    BASE_DIR,
    Settings,
    configure_local_file_logging,
    get_effective_runtime_mode,
    get_user_data_paths,
    is_scheduler_enabled,
    normalize_runtime_mode,
    settings,
    sqlite_url_for_path,
)
import database as db_mod
from database import (
    SessionLocal,
    _migrate_columns,
    backup_sqlite_before_migration,
    ensure_market_tables,
    ensure_settings_tables,
    init_db,
    rebind_database_engine,
    restore_sqlite_backup,
    run_sqlite_migration_with_backup,
)
from data_gateway.openbb_providers import parse_sec_companyfacts
from data_gateway.pit_fundamentals import apply_fundamentals_pit_guard
import main as main_mod
from models.market import FundamentalSnapshotRecord
from models.setting import (
    AppSetting,
    CLOUD_AUTHORITATIVE,
    LOCAL_AUTHORITATIVE,
    SYNCABLE,
    resolve_setting_scope,
)
from schemas.market import BarIdentity
from security.local_auth import generate_local_session_token
from storage.r2_client import R2StorageClient
from trading.vault import CredentialVault

REPO_ROOT = BASE_DIR.parent
PYTHON_BIN = sys.executable


@pytest.fixture()
def restore_global_db_and_settings():
    """Snapshot and restore global database engine & settings after tests that rebind userData."""
    orig_db_url = settings.DATABASE_URL
    orig_udir = settings.QUANTPILOT_USER_DATA_DIR
    orig_mode = settings.RUNTIME_MODE
    orig_init_mode = getattr(settings, "_initial_default_runtime_mode", None)
    orig_sched = settings.ENABLE_SCHEDULER
    orig_token = settings.LOCAL_SESSION_TOKEN
    yield
    settings.QUANTPILOT_USER_DATA_DIR = orig_udir
    settings.RUNTIME_MODE = orig_mode
    settings._initial_default_runtime_mode = orig_init_mode
    settings.ENABLE_SCHEDULER = orig_sched
    settings.LOCAL_SESSION_TOKEN = orig_token
    if settings.DATABASE_URL != orig_db_url or str(db_mod.engine.url) != orig_db_url:
        rebind_database_engine(orig_db_url)


# ---------------------------------------------------------------------------
# 1. B01 Baseline Hygiene (.gitignore, .env.example, ROADMAP & Baseline Dossier)
# ---------------------------------------------------------------------------


def test_b01_gitignore_env_template_and_baseline_docs():
    gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".agents/" in gitignore_text

    res = subprocess.run(
        ["git", "check-ignore", "-q", ".agents/teamwork/PROJECT.md"],
        cwd=str(REPO_ROOT),
        check=False,
    )
    assert res.returncode == 0

    canonical_version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert f"APP_VERSION={canonical_version}" in env_example
    assert "DEBUG=false" in env_example
    assert "RUNTIME_MODE=" in env_example
    assert "QUANTPILOT_USER_DATA_DIR=" in env_example
    assert "LOCAL_SESSION_TOKEN=" in env_example
    # Unified canonical version across root VERSION, .env.example, backend/config.py, frontend & desktop
    assert settings.APP_VERSION == canonical_version

    roadmap_archived = REPO_ROOT / "docs" / "archive" / "ROADMAP.md"
    roadmap_path = roadmap_archived if roadmap_archived.is_file() else (REPO_ROOT / "docs" / "ROADMAP.md")
    assert roadmap_path.is_file()
    roadmap = roadmap_path.read_text(encoding="utf-8")
    assert "Where QuantPilot AI Stands Today (`v4.3.0`)" not in roadmap
    assert "v4.5.0" in roadmap

    # QuantPilot AI 2.0 Tier 1 architecture blueprint is present alongside archived Tier 3 dossiers
    assert (REPO_ROOT / "docs" / "v2_architecture" / "README.md").is_file()

    dossier_archived = REPO_ROOT / "docs" / "archive" / "V45_BASELINE_AND_BENCHMARKS.md"
    dossier_path = (
        dossier_archived
        if dossier_archived.is_file()
        else (REPO_ROOT / "docs" / "V45_BASELINE_AND_BENCHMARKS.md")
    )
    assert dossier_path.is_file()
    dossier = dossier_path.read_text(encoding="utf-8")
    assert "efb445d" in dossier
    for p0_idx in range(1, 12):
        assert f"P0-{p0_idx:02d}" in dossier
    for p1_idx in range(1, 11):
        assert f"P1-{p1_idx:02d}" in dossier
    for p2_idx in range(1, 7):
        assert f"P2-{p2_idx:02d}" in dossier
    assert "P3-01" in dossier and "P3-02" in dossier
    for bench_key in (
        "cached_bars_2000",
        "factor_pool_30",
        "factor_pool_300",
        "factor_pool_1000",
        "single_backtest",
        "grid_backtest",
    ):
        assert bench_key in dossier


# ---------------------------------------------------------------------------
# 2. D02 / A02 / HZ-10 Runtime Mode & CJK / Space / >200-char UserData Isolation
# ---------------------------------------------------------------------------


def test_d02_runtime_mode_normalization_and_scheduler_lock(monkeypatch):
    assert normalize_runtime_mode("local-research") == "local_research"
    assert normalize_runtime_mode("LOCAL_RESEARCH") == "local_research"
    assert normalize_runtime_mode("cloud") == "cloud"
    assert normalize_runtime_mode("development") == "development"
    assert normalize_runtime_mode("", "production") == "cloud"
    assert normalize_runtime_mode("", "development") == "development"

    with pytest.raises(ValueError):
        normalize_runtime_mode("invalid_mode")

    cfg_local = Settings(
        RUNTIME_MODE="local-research",
        ENABLE_SCHEDULER=True,
        DATABASE_URL="sqlite:///:memory:",
    )
    assert cfg_local.RUNTIME_MODE == "local_research"
    assert cfg_local.ENABLE_SCHEDULER is False
    assert is_scheduler_enabled(cfg_local) is False

    # Dynamic ENVIRONMENT monkeypatching compatibility (test_gateway_access.py pattern)
    monkeypatch.delenv("RUNTIME_MODE", raising=False)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert get_effective_runtime_mode() == "cloud"


@pytest.mark.parametrize("env_var_name", ["QUANTPILOT_USER_DATA_DIR", "QP_DATA_DIR"])
def test_a02_userdata_relocation_cjk_spaces_and_over_200_chars(
    tmp_path: Path,
    monkeypatch,
    restore_global_db_and_settings,
    env_var_name: str,
):
    nested_cjk_dir = (
        tmp_path
        / "量化工作站 测试目录"
        / "桌面本地研究 space_level_01_alpha_workstation"
        / "多市场历史快照 space_level_02_parquet_sqlite_wal"
        / "长路径验证目录 space_level_03_exceeds_two_hundred_characters_target"
        / "子空间 04 研究终端数据"
    )
    assert len(str(nested_cjk_dir)) > 200

    # Close any pre-existing default SQLite connection before snapshotting repo backend/data
    db_mod.engine.dispose()
    repo_data_dir = BASE_DIR / "data"
    before_repo_files = (
        {
            p.relative_to(repo_data_dir).as_posix(): p.stat().st_mtime_ns
            for p in repo_data_dir.rglob("*")
        }
        if repo_data_dir.exists()
        else {}
    )

    monkeypatch.delenv("QUANTPILOT_USER_DATA_DIR", raising=False)
    monkeypatch.delenv("QP_DATA_DIR", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv(env_var_name, str(nested_cjk_dir))
    monkeypatch.setattr(settings, "QUANTPILOT_USER_DATA_DIR", "")

    # Cold-import subprocess check: importing config, database, r2_client & vault must perform ZERO repo writes
    sub_env = dict(os.environ)
    sub_env[env_var_name] = str(nested_cjk_dir)
    sub_env.pop("DATABASE_URL", None)
    cold_proc = subprocess.run(
        [
            PYTHON_BIN,
            "-c",
            (
                "import sys; sys.path.insert(0, 'backend'); "
                "import config, database, storage.r2_client, trading.vault; "
                "assert config.resolve_user_data_dir() is not None"
            ),
        ],
        cwd=str(REPO_ROOT),
        env=sub_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cold_proc.returncode == 0, cold_proc.stderr

    paths = get_user_data_paths(ensure_dirs=True)
    assert paths["root"] == nested_cjk_dir.resolve()
    assert "%E9" not in sqlite_url_for_path(paths["sqlite_db"])

    # 1. Rebind & initialize SQLite DB inside <dir>/state/quantpilot_local.db
    rebind_database_engine(sqlite_url_for_path(paths["sqlite_db"]))
    init_db()
    assert paths["sqlite_db"].is_file()

    with SessionLocal() as db:
        db.merge(
            AppSetting(
                key="window_layout",
                value_json=json.dumps({"split": "dual_monitor", "cjk": "正常"}),
                scope=LOCAL_AUTHORITATIVE,
            )
        )
        db.commit()

    # 2. Local Parquet / object storage inside <dir>/market_parquet
    local_r2 = R2StorageClient(endpoint="", access_key_id="", secret_access_key="", bucket="")
    assert local_r2.local_root == paths["market_parquet_dir"]
    local_r2.put_bytes("market/NVDA/1d/test.parquet", b"PAR1-test-payload")
    assert (paths["market_parquet_dir"] / "market" / "NVDA" / "1d" / "test.parquet").is_file()

    # 3. Vault key inside <dir>/state/vault.key
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.delenv("QUANTPILOT_VAULT_KEY_PATH", raising=False)
    local_vault = CredentialVault()
    token = local_vault.encrypt_dict({"api_key": "dummy-local-placeholder"})
    assert local_vault.decrypt_dict(token)["api_key"] == "dummy-local-placeholder"
    assert paths["vault_key_path"].is_file()

    # 4. Logs inside <dir>/logs/quantpilot_local.log
    log_path = configure_local_file_logging()
    assert log_path == paths["log_file"]
    assert paths["log_file"].is_file()

    # 5. Migration backups inside <dir>/backups
    bak = backup_sqlite_before_migration(paths["sqlite_db"])
    assert bak.parent == paths["backups_dir"]
    assert bak.is_file()
    assert Path(f"{bak}.sha256").is_file()

    # Verify ZERO new files or mtime modifications occurred inside repo backend/data
    after_repo_files = (
        {
            p.relative_to(repo_data_dir).as_posix(): p.stat().st_mtime_ns
            for p in repo_data_dir.rglob("*")
        }
        if repo_data_dir.exists()
        else {}
    )
    assert after_repo_files == before_repo_files


# ---------------------------------------------------------------------------
# 3. A34 Pre-Migration WAL-Safe SQLite Backup, SHA-256 Check & Rollback Drill
# ---------------------------------------------------------------------------


def test_a34_sqlite_backup_sha256_integrity_and_rollback_on_failed_migration(tmp_path: Path):
    db_file = tmp_path / "research_upgrade.db"
    backup_dir = tmp_path / "backups"

    # Build a v4.4-style SQLite DB (missing app_settings.scope) with real user research rows + WAL writes
    raw_conn = sqlite3.connect(str(db_file))
    try:
        raw_conn.execute("PRAGMA journal_mode=WAL")
        raw_conn.execute(
            "CREATE TABLE app_settings (key VARCHAR(64) PRIMARY KEY, value_json TEXT NOT NULL, updated_at DATETIME)"
        )
        raw_conn.execute(
            "INSERT INTO app_settings (key, value_json) VALUES (?, ?)",
            ("personal_watchlist", json.dumps(["NVDA", "0700.HK", "600519.SH"])),
        )
        raw_conn.execute(
            "CREATE TABLE research_notes (id INTEGER PRIMARY KEY, symbol TEXT, thesis TEXT)"
        )
        raw_conn.execute(
            "INSERT INTO research_notes (symbol, thesis) VALUES (?, ?)",
            ("NVDA", "Blackwell capex cycle intact"),
        )
        raw_conn.commit()
    finally:
        raw_conn.close()

    eng, _ = db_mod._create_configured_engine(sqlite_url_for_path(db_file))
    try:
        # 1. Simulated failing migration mid-flight -> automatic rollback must preserve original schema & rows
        with pytest.raises(Exception):
            _migrate_columns(
                eng,
                extra_ddl_steps=[
                    "INSERT INTO research_notes (symbol, thesis) VALUES ('CORRUPT', 'partial_uncommitted')",
                    "ALTER TABLE nonexistent_table_a34 ADD COLUMN broken_col INTEGER",
                ],
            )

        backups = sorted(backup_dir.glob("*.bak.db"))
        assert len(backups) >= 1
        assert Path(f"{backups[0]}.sha256").is_file()

        with eng.connect() as conn:
            notes = conn.execute(
                text("SELECT symbol, thesis FROM research_notes ORDER BY id ASC")
            ).fetchall()
            assert notes == [("NVDA", "Blackwell capex cycle intact")]
            wl_raw = conn.execute(
                text("SELECT value_json FROM app_settings WHERE key = 'personal_watchlist'")
            ).scalar_one()
            assert json.loads(wl_raw) == ["NVDA", "0700.HK", "600519.SH"]
            cols_after_rollback = {
                row[1] for row in conn.execute(text("PRAGMA table_info(app_settings)")).fetchall()
            }
            assert "scope" not in cols_after_rollback

        # 2. Tampered SHA-256 sidecar must be rejected by restore_sqlite_backup
        tampered_bak = tmp_path / "tampered.bak.db"
        tampered_bak.write_bytes(backups[0].read_bytes())
        Path(f"{tampered_bak}.sha256").write_text("0" * 64 + f"  {tampered_bak.name}\n", encoding="utf-8")
        with pytest.raises(ValueError, match="SHA-256"):
            restore_sqlite_backup(tampered_bak, tmp_path / "should_not_restore.db")

        # 3. Clean migration succeeds and preserves all user data while adding app_settings.scope
        bak_ok = run_sqlite_migration_with_backup(eng, lambda e: _migrate_columns(e), backup_dir=backup_dir)
        assert bak_ok is not None and bak_ok.is_file()
        with eng.connect() as conn:
            cols_migrated = {
                row[1] for row in conn.execute(text("PRAGMA table_info(app_settings)")).fetchall()
            }
            assert "scope" in cols_migrated
            wl_after = conn.execute(
                text("SELECT value_json FROM app_settings WHERE key = 'personal_watchlist'")
            ).scalar_one()
            assert json.loads(wl_after) == ["NVDA", "0700.HK", "600519.SH"]
    finally:
        eng.dispose()


# ---------------------------------------------------------------------------
# 4. D02 / D06 / A04 / A05 Loopback Token, Origin Guard, Role Cap & Setting Scopes
# ---------------------------------------------------------------------------


def test_a04_a05_d06_local_research_auth_origin_role_and_setting_scopes(
    tmp_path: Path,
    monkeypatch,
    restore_global_db_and_settings,
):
    minted = generate_local_session_token()
    assert len(minted) >= 32

    local_dir = tmp_path / "local_ws"
    session_tok = "local-test_token-session-0123456789abcdef"
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(local_dir))
    monkeypatch.setenv("LOCAL_SESSION_TOKEN", session_tok)
    monkeypatch.setattr(settings, "LOCAL_SESSION_TOKEN", session_tok)
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "cloud-test_secret-1234567890")

    rebind_database_engine(sqlite_url_for_path(get_user_data_paths()["sqlite_db"]))
    init_db()

    client = TestClient(main_mod.app)
    auth_headers = {"X-QuantPilot-Local-Token": session_tok}

    # 1. Missing or wrong token -> 401 LOCAL_SESSION_UNAUTHORIZED
    r_missing = client.get("/api/settings/reachability")
    assert r_missing.status_code == 401
    assert r_missing.json()["code"] == "LOCAL_SESSION_UNAUTHORIZED"
    assert r_missing.json()["detail"] == "LOCAL_SESSION_UNAUTHORIZED"

    r_wrong = client.get(
        "/api/settings/reachability",
        headers={"X-QuantPilot-Local-Token": "wrong-test_token-0000000000"},
    )
    assert r_wrong.status_code == 401
    assert r_wrong.json()["code"] == "LOCAL_SESSION_UNAUTHORIZED"

    # 2. Untrusted cross-origin requests (both GET and OPTIONS preflight, with or without token) -> 403 ORIGIN_FORBIDDEN
    for bad_origin in ("https://evil.example", "http://127.0.0.1.evil.example", "null"):
        r_bad_origin = client.get(
            "/api/settings/reachability",
            headers={**auth_headers, "Origin": bad_origin},
        )
        assert r_bad_origin.status_code == 403
        assert r_bad_origin.json()["code"] == "ORIGIN_FORBIDDEN"
        assert r_bad_origin.json()["detail"] == "ORIGIN_FORBIDDEN"

        r_preflight = client.options(
            "/api/settings/reachability",
            headers={
                "Origin": bad_origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert r_preflight.status_code == 403
        assert r_preflight.json()["code"] == "ORIGIN_FORBIDDEN"

    # 3. Valid loopback Origin + valid token -> 200 OK with immutable local_owner role (even if admin headers spoofed!)
    r_ok = client.get(
        "/api/settings/reachability",
        headers={
            **auth_headers,
            "Origin": "http://127.0.0.1:3123",
            "X-QuantPilot-User-Role": "admin",
            "X-QuantPilot-Service-Secret": "cloud-test_secret-1234567890",
        },
    )
    assert r_ok.status_code == 200
    body_ok = r_ok.json()
    assert body_ok["status"] == "REACHABLE"
    assert body_ok["viewer_role"] == "local_owner"
    assert body_ok["access_tier"] == "LOCAL_RESEARCH"
    assert body_ok["runtime_mode"] == "local_research"
    assert body_ok["capabilities"]["can_execute_live"] is False

    r_health = client.get("/api/settings/health", headers=auth_headers)
    assert r_health.status_code == 200
    h_json = r_health.json()
    assert h_json["auth_context"]["viewer_role"] == "local_owner"
    assert h_json["auth_context"]["access_tier"] == "LOCAL_RESEARCH"
    assert h_json["database_url_masked"] == "sqlite_local"
    assert str(local_dir) not in json.dumps(h_json)

    # 4. Cloud-admin / live-order / broker / bot / formal-approval / worker-dispatch mutations -> 403 LOCAL_ADMIN_FORBIDDEN
    # (Approved P2-B contract: ONLY local_paper(PAPER) intent/confirm/cancel/kill-switch are allowed;
    #  LIVE/non-local_paper targets, accounts CRUD/test, risk-policy, unlock-live, bots, approvals,
    #  and legacy /api/signals/confirm-order remain strictly 403 LOCAL_ADMIN_FORBIDDEN.)
    forbidden_calls = [
        (
            "POST",
            "/api/trading/orders/intent",
            {"symbol": "NVDA", "side": "BUY", "order_type": "MARKET", "quantity": 10, "broker": "okx", "environment": "LIVE"},
        ),
        (
            "POST",
            "/api/trading/accounts",
            {"name": "Live Spoof", "broker": "okx", "environment": "LIVE", "access_mode": "TRADE_ENABLED"},
        ),
        ("POST", "/api/trading/accounts/1/test", {}),
        ("POST", "/api/trading/risk-policy", {"max_order_notional_pct": 0.5}),
        ("POST", "/api/trading/unlock-live", {"confirmation_phrase": "UNLOCK LIVE"}),
        ("POST", "/api/trading/kill-switch", {"active": True, "scope": "live"}),
        ("POST", "/api/trading/approvals", {"strategy_version_id": 1, "account_id": 1}),
        ("POST", "/api/trading/bots", {"name": "bot", "symbol": "NVDA", "strategy_id": "ma_trend_cross"}),
        ("POST", "/api/strategy-lab/versions/1/approve-live", {"approved_by": "spoof"}),
        ("POST", "/api/reports/daily/test-send", {}),
        ("POST", "/api/monitor/scan", {}),
        ("POST", "/api/predictions/train", {}),
        ("POST", "/api/signals/confirm-order", {"symbol": "NVDA", "side": "BUY", "shares": 1}),
    ]
    for method, url, payload in forbidden_calls:
        resp = client.request(
            method,
            url,
            json=payload,
            headers={
                **auth_headers,
                "X-QuantPilot-User-Role": "admin",
                "X-QuantPilot-Service-Secret": "cloud-test_secret-1234567890",
            },
        )
        assert resp.status_code == 403, f"Expected 403 on {method} {url}, got {resp.status_code}"
        assert resp.json()["code"] == "LOCAL_ADMIN_FORBIDDEN"

    # 4b. Approved P2-B local_paper(PAPER) scope: intent/confirm/cancel/kill-switch allowed in local_research
    from trading import execution_service as exec_svc

    monkeypatch.setattr(
        exec_svc.gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 180.0,
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    r_paper_intent = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 1,
            "limit_price": 100.0,
            "stop_loss_price": 90.0,
            "force_human_confirm": True,
        },
        headers=auth_headers,
    )
    assert r_paper_intent.status_code == 200, r_paper_intent.text
    oid = r_paper_intent.json()["order"]["id"]
    r_paper_confirm = client.post(f"/api/trading/orders/{oid}/confirm", headers=auth_headers)
    assert r_paper_confirm.status_code == 200, r_paper_confirm.text
    assert r_paper_confirm.json()["order"]["status"] == "SUBMITTED"
    r_paper_cancel = client.post(f"/api/trading/orders/{oid}/cancel", headers=auth_headers)
    assert r_paper_cancel.status_code == 200, r_paper_cancel.text
    r_paper_ks_on = client.post(
        "/api/trading/kill-switch",
        json={"active": True, "scope": "local_paper", "reason": "local_research paper test"},
        headers=auth_headers,
    )
    assert r_paper_ks_on.status_code == 200, r_paper_ks_on.text
    assert r_paper_ks_on.json()["scope"]["local_paper_only"] is True
    r_paper_ks_off = client.post(
        "/api/trading/kill-switch",
        json={"active": False, "scope": "local_paper", "reason": "reset"},
        headers=auth_headers,
    )
    assert r_paper_ks_off.status_code == 200, r_paper_ks_off.text

    # 5. Setting Scopes (D06): CLOUD_AUTHORITATIVE -> 403 CLOUD_SCOPE_REQUIRED; LOCAL_AUTHORITATIVE & SYNCABLE -> 200 OK
    assert resolve_setting_scope("llm_runtime_config") == LOCAL_AUTHORITATIVE
    assert resolve_setting_scope("personal_watchlist") == SYNCABLE
    assert resolve_setting_scope("daily_report_config") == CLOUD_AUTHORITATIVE

    for method, url, payload in (
        ("PUT", "/api/settings/report", {"enabled": True, "send_time": "08:00"}),
        ("POST", "/api/settings/webhook", {"enabled": True, "provider": "json", "url": "https://example.com/hook"}),
        ("PUT", "/api/settings/daily_report_config", {"value": {"enabled": False}}),
        ("PUT", "/api/settings/cloud_prod_override", {"value": {"strict": True}}),
    ):
        r_cloud = client.request(method, url, json=payload, headers=auth_headers)
        assert r_cloud.status_code == 403
        assert r_cloud.json()["code"] == "CLOUD_SCOPE_REQUIRED"

    r_local_setting = client.put(
        "/api/settings/window_layout",
        json={"value": {"left_sidebar": 240, "chart_panes": 2}},
        headers=auth_headers,
    )
    assert r_local_setting.status_code == 200
    assert r_local_setting.json()["scope"] == LOCAL_AUTHORITATIVE

    r_sync_setting = client.put(
        "/api/settings/user_preferences",
        json={"value": {"theme": "dark", "surface": "crisp"}},
        headers=auth_headers,
    )
    assert r_sync_setting.status_code == 200
    assert r_sync_setting.json()["scope"] == SYNCABLE

    r_llm = client.post(
        "/api/settings/llm",
        json={"provider": "deepseek", "timeout_seconds": 12.0},
        headers=auth_headers,
    )
    assert r_llm.status_code == 200
    assert r_llm.json()["scope"] == LOCAL_AUTHORITATIVE

    r_list = client.get("/api/settings", headers=auth_headers)
    assert r_list.status_code == 200
    items_by_key = {item["key"]: item for item in r_list.json()["items"]}
    assert items_by_key["window_layout"]["scope"] == LOCAL_AUTHORITATIVE
    assert items_by_key["user_preferences"]["scope"] == SYNCABLE
    assert items_by_key["daily_report_config"]["scope"] == CLOUD_AUTHORITATIVE


# ---------------------------------------------------------------------------
# 5. B02 / A12 Point-in-Time Fundamentals & Null-vs-Zero Honesty
# ---------------------------------------------------------------------------


def test_b02_a12_pit_fundamentals_cutoff_and_null_vs_zero_honesty(
    tmp_path: Path,
    monkeypatch,
    restore_global_db_and_settings,
):
    # 1. SEC XBRL companyfacts parser extracts disclosed_at_utc from 'filed' date
    sec_payload = {
        "entityName": "NVIDIA CORP",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "fp": "FY", "end": "2025-01-26", "filed": "2025-02-26", "val": 130_497_000_000},
                            {"form": "10-K", "fp": "FY", "end": "2024-01-28", "filed": "2024-02-21", "val": 60_922_000_000},
                        ]
                    }
                }
            }
        },
    }
    parsed_sec = parse_sec_companyfacts(sec_payload)
    assert parsed_sec["disclosed_at_utc"] == "2025-02-26T23:59:59+00:00"
    assert parsed_sec["available_at_utc"] == "2025-02-26T23:59:59+00:00"

    # 2. End-to-end DB + API + Scoring + Research PIT cutoff guard
    pit_dir = tmp_path / "pit_ws"
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(pit_dir))
    monkeypatch.delenv("RUNTIME_MODE", raising=False)
    rebind_database_engine(sqlite_url_for_path(get_user_data_paths()["sqlite_db"]))
    ensure_market_tables()
    ensure_settings_tables()

    from data_gateway.gateway import gateway

    gateway.cache.invalidate_prefix("fundamentals:NVDA")

    with SessionLocal() as db:
        db.merge(
            FundamentalSnapshotRecord(
                symbol="NVDA",
                canonical_symbol="NVDA",
                name="NVIDIA Corporation",
                market="us_equity",
                market_timezone="America/New_York",
                currency="USD",
                sector="Technology",
                industry="Semiconductors",
                market_cap=3_100_000_000_000.0,
                pe_ttm=46.5,
                pb=None,  # Missing PB must stay None, NEVER 0.0
                roe=0.72,
                gross_margin=0.75,
                operating_margin=0.61,
                dividend_yield=0.0,  # Genuine reported 0.0 preserved when PIT passes
                source="sec_edgar+yfinance",
                quality_status="DELAYED",
                disclosed_at_utc=datetime(2026, 2, 26, 23, 59, 59),
                available_at_utc=datetime(2026, 2, 26, 23, 59, 59),
                fetched_at=datetime(2026, 2, 27, 1, 0, 0),
                updated_at=datetime(2026, 2, 27, 1, 0, 0),
            )
        )
        db.commit()

    client = TestClient(main_mod.app)

    # Cutoff BEFORE disclosure (2026-01-15 < 2026-02-26): future fundamentals MUST be excluded (None, never 0)
    r_before = client.get(
        "/api/market/fundamentals/NVDA",
        params={"as_of_utc": "2026-01-15T00:00:00Z"},
    )
    assert r_before.status_code == 200
    snap_before = r_before.json()
    assert snap_before["pit_filtered"] is True
    assert snap_before["pit_status"] == "PIT_EXCLUDED_FUTURE"
    assert snap_before["pe_ttm"] is None
    assert snap_before["market_cap"] is None
    assert snap_before["pb"] is None
    assert snap_before["roe"] is None
    assert snap_before["dividend_yield"] is None
    assert snap_before["disclosed_at_utc"].startswith("2026-02-26T23:59:59")

    # Cutoff AFTER disclosure (2026-03-05 >= 2026-02-26): fundamentals pass PIT; missing pb stays None & genuine 0.0 preserved
    r_after = client.get(
        "/api/market/fundamentals/NVDA",
        params={"as_of_utc": "2026-03-05T00:00:00Z"},
    )
    assert r_after.status_code == 200
    snap_after = r_after.json()
    assert snap_after["pit_filtered"] is False
    assert snap_after["pit_status"] == "PIT_PASS"
    assert snap_after["pe_ttm"] == pytest.approx(46.5)
    assert snap_after["pb"] is None
    assert snap_after["dividend_yield"] == 0.0

    # Verify InvestmentScorer / ScoreFusionEngine does NOT leak live quote pe_ratio/market_cap when pit_filtered is True
    from scoring.fusion import ScoreFusionEngine

    fake_quote = {
        "symbol": "NVDA",
        "name": "NVIDIA",
        "price": 130.0,
        "change_percent": 1.2,
        "pe_ratio": 99.9,
        "pb_ratio": 35.0,
        "market_cap": 3_200_000_000_000.0,
        "quality_status": "REALTIME",
        "source": "mock_live_quote",
        "updated_at": "2026-03-10T00:00:00Z",
    }
    fake_bars = [
        {
            "date": f"2025-11-{(i % 28) + 1:02d}",
            "open": 100.0 + i,
            "high": 102.0 + i,
            "low": 99.0 + i,
            "close": 101.0 + i,
            "volume": 5_000_000.0,
        }
        for i in range(40)
    ]
    pit_score = ScoreFusionEngine.evaluate_symbol(
        "NVDA",
        save_to_db=False,
        as_of_utc="2026-01-15T00:00:00Z",
        _prefetched={
            "quote": fake_quote,
            "bars": fake_bars,
            "bar_provenance": {"source": "mock"},
            "benchmark_bars": fake_bars,
            "fundamentals": apply_fundamentals_pit_guard(snap_after, as_of_utc="2026-01-15T00:00:00Z"),
            "overview": {"vix_level": 18.0, "vix_available": True, "indices": {}},
        },
    )
    assert pit_score["fundamentals_summary"]["pit_filtered"] is True
    assert pit_score["fundamentals_summary"]["pe_ttm"] is None
    assert pit_score["fundamentals_summary"]["pb"] is None
    assert pit_score["fundamentals_summary"]["market_cap"] is None


# ---------------------------------------------------------------------------
# 6. E02 / A39 / HZ-02 / HZ-03 / HZ-09 OpenAPI Authority, Nulls, Extra Keys & Sync
# ---------------------------------------------------------------------------


def test_e02_a39_openapi_typed_coverage_extra_keys_numpy_and_sync_gate(monkeypatch):
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from check_openapi_sync import audit_typed_response_coverage

    main_mod.app.openapi_schema = None
    spec = main_mod.app.openapi()
    assert audit_typed_response_coverage(spec) == []

    # Canonical 18-field BarIdentity schema registered in OpenAPI components.schemas
    bar_identity_schema = spec["components"]["schemas"]["BarIdentity"]
    expected_18_fields = {
        "instrument_id",
        "market",
        "symbol",
        "venue",
        "quote_currency",
        "asset_type",
        "interval",
        "source_id",
        "adjustment",
        "exchange_timezone",
        "session_date",
        "bar_start_utc",
        "bar_end_utc",
        "available_at_utc",
        "fetched_at_utc",
        "closed",
        "quality",
        "dataset_version",
    }
    assert expected_18_fields.issubset(set(bar_identity_schema["properties"].keys()))
    assert expected_18_fields.issubset(set(BarIdentity.model_fields.keys()))

    # 5 bare list endpoints remain JSON arrays (HZ-03) and /api/market/stream is text/event-stream
    for list_path in (
        "/api/market/quotes",
        "/api/market/bars/{symbol}",
        "/api/market/status",
        "/api/scoring/history/{symbol}",
        "/api/backtest/strategies",
    ):
        schema_200 = spec["paths"][list_path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema_200["type"] == "array"

    stream_content = spec["paths"]["/api/market/stream"]["get"]["responses"]["200"]["content"]
    assert "text/event-stream" in stream_content
    assert "application/json" not in stream_content

    # HZ-02 + NumPy scalar serialization + A39 null preservation via TestClient
    from data_gateway.gateway import gateway

    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 188.5,
            "pe_ratio": None,  # Explicit None must serialize as JSON null, never 0
            "pb_ratio": None,
            "market_cap": None,
            "dividend_yield": 0.0,
            "quality_status": "REALTIME",
            "source": "mock_test",
            "dynamic_extra_key_hz02": "preserved_intact",
            "numpy_bool_flag": np.bool_(True),
            "numpy_float_metric": np.float64(12.34),
            "numpy_int_count": np.int64(7),
        },
    )
    client = TestClient(main_mod.app)
    rq = client.get("/api/market/quote/NVDA")
    assert rq.status_code == 200
    q_body = rq.json()
    assert q_body["pe_ratio"] is None
    assert q_body["pb_ratio"] is None
    assert q_body["market_cap"] is None
    assert q_body["dividend_yield"] == 0.0
    assert q_body["dynamic_extra_key_hz02"] == "preserved_intact"
    assert q_body["numpy_bool_flag"] is True
    assert q_body["numpy_float_metric"] == pytest.approx(12.34)
    assert q_body["numpy_int_count"] == 7

    # Offline check_openapi_sync.py passes even when INTERNAL_SERVICE_SECRET & production mode are active (HZ-09)
    env_prod = dict(os.environ)
    env_prod["INTERNAL_SERVICE_SECRET"] = "ci-test_secret-1234567890"
    env_prod["ENVIRONMENT"] = "production"
    sync_proc = subprocess.run(
        [PYTHON_BIN, str(REPO_ROOT / "scripts" / "check_openapi_sync.py")],
        cwd=str(REPO_ROOT),
        env=env_prod,
        capture_output=True,
        text=True,
        check=False,
    )
    assert sync_proc.returncode == 0, sync_proc.stderr

    # Verify retired 1.x Next.js settings/BFF routes are absent and 2.0 Vite SPA + Electron policy are synced
    assert not (REPO_ROOT / "frontend" / "src" / "app" / "settings" / "page.tsx").exists()
    assert not (REPO_ROOT / "frontend" / "src" / "app" / "api" / "qp" / "[...path]" / "route.ts").exists()

    settings_tsx = (REPO_ROOT / "frontend" / "src" / "pages" / "SettingsPage.tsx").read_text(encoding="utf-8")
    lib = REPO_ROOT / "frontend" / "src" / "lib"
    api_v2_ts = (lib / "apiV2.ts").read_text(encoding="utf-8")
    assert 'export * from "./api/workbench"' in api_v2_ts
    assert 'from "./openapiClient"' in api_v2_ts
    assert 'from "./api/transport"' in (lib / "openapiClient.ts").read_text(encoding="utf-8")
    api_v2_ts += (lib / "api" / "workbench.ts").read_text(encoding="utf-8")
    api_v2_ts += (lib / "api" / "transport.ts").read_text(encoding="utf-8")
    openapi_ts = (REPO_ROOT / "frontend" / "src" / "lib" / "generated" / "openapi.ts").read_text(encoding="utf-8")
    security_policy_ts = (REPO_ROOT / "desktop" / "main" / "securityPolicy.ts").read_text(encoding="utf-8")

    for sym in (
        "fetchDataManagerOverview",
        "fetchAiPrivacyStatus",
        "fetchPortfolioBackups",
        "fetchVpsStatus",
        "classifyVpsStateTone",
        "classifyTier0ProviderStatus",
        "sanitizeBackupFilename",
    ):
        assert sym in settings_tsx, f"SettingsPage.tsx missing 2.0 fail-closed data/status helper {sym!r}"

    assert "window.quantpilotDesktop" in api_v2_ts
    assert "live_execution_locked_off" in api_v2_ts
    assert "cross_book_sum_forbidden" in api_v2_ts
    assert "BarIdentity" in openapi_ts
    assert "/api/v2/" in openapi_ts

    assert "X-QuantPilot-Local-Token" in security_policy_ts
    assert "attachLocalApiHeaderInjection" in security_policy_ts
    assert 'APP_PROTOCOL_HOST = "quantpilot.local"' in security_policy_ts


# ---------------------------------------------------------------------------
# 7. E01 / A37 Reproducible Offline Performance Baseline Suite (quick mode)
# ---------------------------------------------------------------------------


def test_e01_a37_bench_baseline_quick_reproducible_metrics(tmp_path: Path):
    out_json = tmp_path / "bench_quick.json"
    proc = subprocess.run(
        [
            PYTHON_BIN,
            str(REPO_ROOT / "scripts" / "bench_baseline.py"),
            "--mode",
            "quick",
            "--json-out",
            str(out_json),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert out_json.is_file()

    report: Dict[str, Any] = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["mode"] == "quick"
    assert report["network_calls"] == 0
    assert report["peak_rss_mb"] > 0

    expected_workloads = {
        "cached_bars_2000",
        "factor_pool_30",
        "factor_pool_300",
        "factor_pool_1000",
        "single_backtest",
        "grid_backtest",
    }
    benchmarks = report["benchmarks"]
    assert set(benchmarks.keys()) == expected_workloads

    for name, m in benchmarks.items():
        assert m["sample_count"] > 0, name
        assert 0.0 < m["p50_ms"] <= m["p75_ms"] <= m["p95_ms"], (name, m)
        assert m["rss_mb"] > 0.0, name
        assert len(m["raw_samples_ms"]) == m["sample_count"], name


# ---------------------------------------------------------------------------
# 8. Iteration 2 Boundary Hardening Regressions (Fix Groups A, B, C & D)
# ---------------------------------------------------------------------------


def test_a02_env_template_sqlite_relocation_and_dynamic_rebind_zero_legacy_leak(
    tmp_path: Path,
    monkeypatch,
    restore_global_db_and_settings,
):
    # 1. Copying .env.example (DATABASE_URL=sqlite:///./data/quantpilot.db) must still relocate to userData
    env_copy = tmp_path / "copied.env"
    env_copy.write_text((REPO_ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    udir = tmp_path / "userdata_量化工作站 模板测试"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(udir))

    s_relocated = Settings(_env_file=str(env_copy))
    assert s_relocated.DATABASE_URL == sqlite_url_for_path(udir / "state" / "quantpilot_local.db")

    # Explicit non-default custom DB URL override must still be respected
    custom_db = tmp_path / "explicit_custom.db"
    s_custom = Settings(
        _env_file=str(env_copy),
        DATABASE_URL=sqlite_url_for_path(custom_db),
    )
    assert s_custom.DATABASE_URL == sqlite_url_for_path(custom_db)

    # 2. In-process dynamic QP_DATA_DIR + rebind_database_engine() must leave ZERO files in legacy dir
    legacy_dir = tmp_path / "fake_legacy_data"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_db = legacy_dir / "quantpilot.db"

    monkeypatch.delenv("QUANTPILOT_USER_DATA_DIR", raising=False)
    monkeypatch.delenv("QP_DATA_DIR", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(settings, "QUANTPILOT_USER_DATA_DIR", "")
    rebind_database_engine(sqlite_url_for_path(legacy_db))
    assert list(legacy_dir.glob("*")) == []

    dyn_udir = tmp_path / "dynamic_rebind_量化工作站 測試"
    dyn_tok = "dyn-test_token-0123456789abcdef0123456789"
    monkeypatch.setenv("QP_DATA_DIR", str(dyn_udir))
    monkeypatch.setenv("RUNTIME_MODE", "local-research")
    monkeypatch.setenv("LOCAL_SESSION_TOKEN", dyn_tok)
    rebind_database_engine()

    client = TestClient(main_mod.app)
    hdrs = {"X-QuantPilot-Local-Token": dyn_tok}

    r_cfg_get = client.get("/api/settings/config", headers=hdrs)
    assert r_cfg_get.status_code == 200
    assert r_cfg_get.json()["persisted"] is True

    r_cfg_post = client.post(
        "/api/settings/config",
        json={"scoring_weights": {"investment_weight": 0.55, "timing_weight": 0.45}},
        headers=hdrs,
    )
    assert r_cfg_post.status_code == 200
    assert r_cfg_post.json()["persisted"] is True

    for endpoint in (
        "/api/settings/report",
        "/api/signals/ledger",
        "/api/signals/daily-brief",
        "/api/signals/webhook/events",
    ):
        resp = client.get(endpoint, headers=hdrs)
        assert resp.status_code == 200, (endpoint, resp.status_code, resp.text)

    assert list(legacy_dir.glob("*")) == []
    assert (dyn_udir / "state" / "quantpilot_local.db").is_file()


def test_a04_strict_token_floor_whitespace_padding_env_override_and_whitespace_origin(
    tmp_path: Path,
    monkeypatch,
    restore_global_db_and_settings,
):
    import asyncio
    from security.local_auth import QuantPilotHttpError, verify_local_session_token

    monkeypatch.setenv("RUNTIME_MODE", "local-research")
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(tmp_path / "auth_strict_ws"))
    rebind_database_engine()
    init_db()

    client = TestClient(main_mod.app)

    # 1. Short (<32-char) LOCAL_SESSION_TOKEN must fail closed with 401
    for weak_tok in ("", "x", "short", "a" * 31):
        monkeypatch.setenv("LOCAL_SESSION_TOKEN", weak_tok)
        monkeypatch.setattr(settings, "LOCAL_SESSION_TOKEN", weak_tok)
        r_weak = client.get(
            "/api/settings/reachability",
            headers={"X-QuantPilot-Local-Token": weak_tok} if weak_tok else {},
        )
        assert r_weak.status_code == 401
        assert r_weak.json()["code"] == "LOCAL_SESSION_UNAUTHORIZED"

    # 2. Valid >=32-char token: leading/trailing ASCII & Unicode whitespace must be rejected with 401
    valid_tok = "qp-local-test_token-0123456789abcdef0123456789"
    assert len(valid_tok) >= 32
    monkeypatch.setenv("LOCAL_SESSION_TOKEN", valid_tok)
    monkeypatch.setattr(settings, "LOCAL_SESSION_TOKEN", valid_tok)

    for padded in (f"  {valid_tok}  ", f" {valid_tok}", f"{valid_tok} "):
        r_pad = client.get(
            "/api/settings/reachability",
            headers={"X-QuantPilot-Local-Token": padded},
        )
        assert r_pad.status_code == 401
        assert r_pad.json()["code"] == "LOCAL_SESSION_UNAUTHORIZED"

    for direct_bad in (f"\xa0{valid_tok}\xa0", f"\t{valid_tok}\t", f"{valid_tok}\n"):
        with pytest.raises(QuantPilotHttpError) as exc_info:
            verify_local_session_token(direct_bad, valid_tok)
        assert exc_info.value.status_code == 401

    # Raw ASGI scope probe with \t padding and duplicate token headers
    async def _run_raw_asgi(raw_headers):
        captured = {}

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                captured["status"] = message["status"]
            elif message["type"] == "http.response.body":
                captured["body"] = captured.get("body", b"") + message.get("body", b"")

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/settings/reachability",
            "raw_path": b"/api/settings/reachability",
            "query_string": b"",
            "headers": raw_headers,
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8000),
        }
        await main_mod.app(scope, receive, send)
        return captured["status"], json.loads(captured["body"].decode("utf-8"))

    st_tab, body_tab = asyncio.run(
        _run_raw_asgi([(b"x-quantpilot-local-token", f"\t{valid_tok}\t".encode("utf-8"))])
    )
    assert st_tab == 401 and body_tab["code"] == "LOCAL_SESSION_UNAUTHORIZED"

    st_dup, body_dup = asyncio.run(
        _run_raw_asgi(
            [
                (b"x-quantpilot-local-token", valid_tok.encode("utf-8")),
                (b"x-quantpilot-local-token", valid_tok.encode("utf-8")),
            ]
        )
    )
    assert st_dup == 401 and body_dup["code"] == "LOCAL_SESSION_UNAUTHORIZED"

    # 3. Whitespace-only / empty / newline-suffixed Origin headers -> 403 ORIGIN_FORBIDDEN on GET & OPTIONS
    for bad_origin in ("", "   ", "\t"):
        r_get_origin = client.get(
            "/api/settings/reachability",
            headers={"X-QuantPilot-Local-Token": valid_tok, "Origin": bad_origin},
        )
        assert r_get_origin.status_code == 403
        assert r_get_origin.json() == {"detail": "ORIGIN_FORBIDDEN", "code": "ORIGIN_FORBIDDEN"}

        r_opt_origin = client.options(
            "/api/settings/reachability",
            headers={"Origin": bad_origin, "Access-Control-Request-Method": "POST"},
        )
        assert r_opt_origin.status_code == 403
        assert r_opt_origin.json() == {"detail": "ORIGIN_FORBIDDEN", "code": "ORIGIN_FORBIDDEN"}

    st_nl, body_nl = asyncio.run(
        _run_raw_asgi(
            [
                (b"origin", b"http://127.0.0.1:3000\n"),
                (b"x-quantpilot-local-token", valid_tok.encode("utf-8")),
            ]
        )
    )
    assert st_nl == 403 and body_nl["code"] == "ORIGIN_FORBIDDEN"

    # 4. Clearing os.environ["LOCAL_SESSION_TOKEN"] = "" must immediately revoke stale settings.LOCAL_SESSION_TOKEN
    monkeypatch.setattr(settings, "LOCAL_SESSION_TOKEN", valid_tok)
    monkeypatch.setenv("LOCAL_SESSION_TOKEN", "")
    r_revoked = client.get(
        "/api/settings/reachability",
        headers={"X-QuantPilot-Local-Token": valid_tok},
    )
    assert r_revoked.status_code == 401
    assert r_revoked.json()["code"] == "LOCAL_SESSION_UNAUTHORIZED"


def test_d06_case_insensitive_setting_scopes_and_orm_auto_population(
    tmp_path: Path,
    monkeypatch,
    restore_global_db_and_settings,
):
    valid_tok = "scope-test_token-0123456789abcdef0123456789"
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(tmp_path / "scope_ws"))
    monkeypatch.setenv("LOCAL_SESSION_TOKEN", valid_tok)
    rebind_database_engine()
    init_db()

    client = TestClient(main_mod.app)
    hdrs = {"X-QuantPilot-Local-Token": valid_tok}

    for mixed_cloud_key in (
        "DAILY_REPORT_CONFIG",
        "Risk_Policy",
        "Trend_Webhook_Config",
        "TV_WEBHOOK_BRIDGE_CONFIG",
        "Kill_Switch",
        "Strategy_Approval",
    ):
        assert resolve_setting_scope(mixed_cloud_key) == CLOUD_AUTHORITATIVE
        resp = client.put(
            f"/api/settings/{mixed_cloud_key}",
            json={"value": {"enabled": False}},
            headers=hdrs,
        )
        assert resp.status_code == 403, mixed_cloud_key
        assert resp.json()["code"] == "CLOUD_SCOPE_REQUIRED"

    r_cfg_cloud_key = client.post(
        "/api/settings/config",
        json={"DAILY_REPORT_CONFIG": {"enabled": False}},
        headers=hdrs,
    )
    assert r_cfg_cloud_key.status_code == 403
    assert r_cfg_cloud_key.json()["code"] == "CLOUD_SCOPE_REQUIRED"

    # Mixed-case SYNCABLE key normalizes to canonical lowercase key with SYNCABLE scope
    r_wl = client.put(
        "/api/settings/Personal_Watchlist",
        json={"value": ["NVDA", "AAPL"]},
        headers=hdrs,
    )
    assert r_wl.status_code == 200
    assert r_wl.json()["key"] == "personal_watchlist"
    assert r_wl.json()["scope"] == SYNCABLE

    # Direct ORM insert without explicit scope auto-populates canonical scope via SQLAlchemy listener
    with SessionLocal() as db:
        db.merge(AppSetting(key="daily_report_config", value_json="{}"))
        db.merge(AppSetting(key="watchlist_groups", value_json="[]"))
        db.commit()
        r1 = db.query(AppSetting).filter_by(key="daily_report_config").one()
        r2 = db.query(AppSetting).filter_by(key="watchlist_groups").one()
        assert r1.scope == CLOUD_AUTHORITATIVE
        assert r2.scope == SYNCABLE


def test_a34_restore_sqlite_backup_mandatory_sidecar_and_corrupt_header_rejection(tmp_path: Path):
    src_db = tmp_path / "orig.db"
    conn = sqlite3.connect(str(src_db))
    try:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO items (name) VALUES ('keep_me')")
        conn.commit()
    finally:
        conn.close()

    bak = backup_sqlite_before_migration(src_db, backup_dir=tmp_path / "baks")

    # 1. Missing .sha256 sidecar must raise ValueError by default
    rogue_bak = tmp_path / "rogue_without_sidecar.bak.db"
    rogue_bak.write_bytes(bak.read_bytes())
    with pytest.raises(ValueError, match="sidecar"):
        restore_sqlite_backup(rogue_bak, tmp_path / "out1.db")

    # 2. Corrupted SQLite header bytes must raise ValueError (never raw sqlite3.DatabaseError)
    corrupt_bak = tmp_path / "corrupt_header.bak.db"
    raw_bytes = bytearray(bak.read_bytes())
    raw_bytes[:16] = b"CORRUPTED_HEADER"
    corrupt_bak.write_bytes(bytes(raw_bytes))
    digest = db_mod._sha256_file(corrupt_bak)
    Path(f"{corrupt_bak}.sha256").write_text(f"{digest}  {corrupt_bak.name}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="integrity"):
        restore_sqlite_backup(corrupt_bak, tmp_path / "out2.db")
    with pytest.raises(ValueError, match="integrity"):
        restore_sqlite_backup(corrupt_bak, tmp_path / "out3.db", require_checksum=False)


def test_b02_a12_research_brief_pit_isolation_malformed_as_of_and_unavailable_404(
    tmp_path: Path,
    monkeypatch,
    restore_global_db_and_settings,
):
    from data_gateway.gateway import gateway

    pit_dir = tmp_path / "pit_full_isolation"
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(pit_dir))
    monkeypatch.delenv("RUNTIME_MODE", raising=False)
    rebind_database_engine()
    init_db()
    gateway.cache.invalidate_prefix("fundamentals:")

    # Seed NVDA fundamental snapshot disclosed at 2026-05-15T20:00:00Z
    with SessionLocal() as db:
        db.merge(
            FundamentalSnapshotRecord(
                symbol="NVDA",
                canonical_symbol="NVDA",
                name="NVIDIA Corporation",
                market="us_equity",
                market_timezone="America/New_York",
                currency="USD",
                sector="Technology",
                industry="Semiconductors",
                market_cap=2_500_000_000_000.0,
                pe_ttm=18.5,
                pb=4.2,
                roe=0.32,
                gross_margin=0.74,
                operating_margin=0.60,
                revenue_growth_yoy=0.55,
                earnings_growth_yoy=0.62,
                source="sec_edgar+yfinance",
                quality_status="DELAYED",
                disclosed_at_utc=datetime(2026, 5, 15, 20, 0, 0),
                available_at_utc=datetime(2026, 5, 15, 20, 0, 0),
                fetched_at=datetime(2026, 5, 15, 21, 0, 0),
                updated_at=datetime(2026, 5, 15, 21, 0, 0),
            )
        )
        db.commit()

    live_quote_stub = {
        "symbol": "NVDA",
        "canonical_symbol": "NVDA",
        "name": "NVIDIA Corporation",
        "market": "us_equity",
        "currency": "USD",
        "price": 140.0,
        "change_percent": 1.5,
        "pe_ratio": 42.5,
        "pb_ratio": 9.8,
        "market_cap": 3_450_000_000_000.0,
        "quality_status": "REALTIME",
        "source": "mock_live_quote",
        "updated_at": "2026-06-01T15:00:00Z",
    }
    bars_stub = [
        {
            "date": f"2026-03-{(i % 28) + 1:02d}",
            "open": 110.0 + i * 0.5,
            "high": 112.0 + i * 0.5,
            "low": 109.0 + i * 0.5,
            "close": 111.0 + i * 0.5,
            "volume": 10_000_000.0,
        }
        for i in range(45)
    ]
    monkeypatch.setattr(gateway, "get_quote", lambda sym, force_refresh=False: dict(live_quote_stub, symbol=sym, canonical_symbol=sym))
    monkeypatch.setattr(
        gateway,
        "get_bars_with_provenance",
        lambda sym, period="2y", interval="1d", force_refresh=False: (list(bars_stub), {"source": "mock_bars", "quality_status": "DELAYED"}),
    )
    monkeypatch.setattr(
        gateway,
        "get_market_overview",
        lambda: {"vix_level": 17.5, "vix_available": True, "indices": {}},
    )

    client = TestClient(main_mod.app)

    # 1. Historical as_of_utc BEFORE disclosure (including +08:00 timezone boundary 23:00+08:00 == 15:00Z < 20:00Z):
    #    ZERO live quote pe_ratio (42.5) or market_cap (3.45T / 2.50T) may leak into /api/research/NVDA!
    for cutoff in ("2026-05-01T12:00:00+08:00", "2026-05-15T23:00:00+08:00"):
        r_res = client.get("/api/research/NVDA", params={"as_of_utc": cutoff})
        assert r_res.status_code == 200, (cutoff, r_res.text)
        brief = r_res.json()
        assert brief["provenance"]["fundamentals_pit_filtered"] is True
        serialized = json.dumps(
            {
                "evidences": brief["evidences"],
                "ten_dimensions": brief["ten_dimensions"],
                "facts": brief["facts"],
                "executive_summary": brief["executive_summary"],
            },
            ensure_ascii=False,
        )
        assert "42.5" not in serialized
        assert "18.5" not in serialized
        assert "3.45T" not in serialized
        assert "2.50T" not in serialized
        assert "当前市值 数据暂缺" in brief["ten_dimensions"][0]["content"]
        assert "PE(TTM) 数据暂缺" in brief["ten_dimensions"][4]["content"]

    # After disclosure (2026-05-16T00:00:00Z): disclosed fundamentals (18.50x, 2.50T) pass cleanly
    r_after = client.get("/api/research/NVDA", params={"as_of_utc": "2026-05-16T00:00:00Z"})
    assert r_after.status_code == 200
    after_brief = r_after.json()
    assert after_brief["provenance"]["fundamentals_pit_filtered"] is False
    assert "2.50T" in after_brief["ten_dimensions"][0]["content"]
    assert "18.50x" in after_brief["ten_dimensions"][4]["content"]

    # 2. Malformed as_of_utc -> HTTP 400 INVALID_PARAMETER across fundamentals, scoring & research
    for bad_ts in ("not-a-valid-iso-date", "   "):
        for url in (
            "/api/market/fundamentals/NVDA",
            "/api/scoring/evaluate/NVDA",
            "/api/research/NVDA",
        ):
            r_bad = client.get(url, params={"as_of_utc": bad_ts})
            assert r_bad.status_code == 400, (url, bad_ts, r_bad.status_code, r_bad.text)
            assert r_bad.json()["code"] == "INVALID_PARAMETER"

        r_custom_bad = client.post(
            "/api/scoring/custom-evaluate",
            json={"symbol": "NVDA", "as_of_utc": bad_ts},
        )
        assert r_custom_bad.status_code == 400
        assert r_custom_bad.json()["code"] == "INVALID_PARAMETER"

    # 3. UNAVAILABLE fundamentals must still return HTTP 404 even when historical as_of_utc is supplied
    monkeypatch.setattr(
        gateway,
        "get_fundamentals",
        lambda sym, force_refresh=False, as_of_utc=None: apply_fundamentals_pit_guard(
            {
                "symbol": sym,
                "canonical_symbol": sym,
                "market": "us_equity",
                "provenance": {"source": "none", "quality_status": "UNAVAILABLE", "fetched_at": "2026-06-01T00:00:00Z"},
            },
            as_of_utc=as_of_utc,
        ),
    )
    r_unavail = client.get(
        "/api/market/fundamentals/AAPL",
        params={"as_of_utc": "2020-01-01T00:00:00Z"},
    )
    assert r_unavail.status_code == 404
    assert r_unavail.json()["code"] == "FUNDAMENTALS_UNAVAILABLE"

    # 4. get_fundamentals runtime timeout/failure under valid historical as_of_utc must NEVER leak live quote valuation
    def _timeout_fundamentals(*_args, **_kwargs):
        raise TimeoutError("simulated upstream/DB timeout")

    monkeypatch.setattr(gateway, "get_fundamentals", _timeout_fundamentals)

    r_score_timeout = client.get(
        "/api/scoring/evaluate/NVDA",
        params={"as_of_utc": "2026-05-01T12:00:00+08:00"},
    )
    assert r_score_timeout.status_code == 200
    st_body = r_score_timeout.json()
    assert st_body["fundamentals_summary"]["pit_filtered"] is True
    assert st_body["fundamentals_summary"]["pit_status"] == "UNAVAILABLE_AT_AS_OF"
    assert st_body["fundamentals_summary"]["pe_ttm"] is None
    assert st_body["fundamentals_summary"]["pb"] is None
    assert st_body["fundamentals_summary"]["market_cap"] is None
    assert st_body["provenance"]["investment"]["measured_inputs"] == {}
    assert st_body["provenance"]["risk"]["measured_inputs"]["pe_ratio"] is None

    r_res_timeout = client.get(
        "/api/research/NVDA",
        params={"as_of_utc": "2026-05-01T12:00:00+08:00"},
    )
    assert r_res_timeout.status_code == 200
    rt_body = r_res_timeout.json()
    assert rt_body["provenance"]["fundamentals_pit_status"] == "UNAVAILABLE_AT_AS_OF"
    assert "42.5" not in json.dumps(rt_body["ten_dimensions"], ensure_ascii=False)
    assert "3.45T" not in json.dumps(rt_body["ten_dimensions"], ensure_ascii=False)


def test_a04_bff_route_ts_origin_token_floor_and_cloud_fallback(tmp_path: Path, monkeypatch):
    """Verify 1.x Next.js BFF is retired and 2.0 Electron securityPolicy.ts + local_auth enforce origin, token floor & CSP."""
    from security.local_auth import QuantPilotHttpError, is_valid_loopback_origin, verify_local_session_token

    # 1. Retired Next.js BFF route must remain physically absent in QuantPilot AI 2.0
    assert not (REPO_ROOT / "frontend" / "src" / "app" / "api" / "qp" / "[...path]" / "route.ts").exists()
    assert not (REPO_ROOT / "frontend" / "src" / "app").exists()

    # 2. Execute Electron 2.0 `desktop/main/securityPolicy.ts` in Node to verify origin guard,
    #    transparent token injection, and fail-closed CSP without relying on desktop/node_modules
    probe_js = tmp_path / "run_security_policy_probe.cjs"
    probe_js.write_text(
        r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const Module = require("node:module");
const path = require("node:path");

const repoRoot = process.env.QP_REPO_ROOT;
const desktopRoot = path.join(repoRoot, "desktop");
const tsPath = [
  path.join(repoRoot, "frontend", "node_modules", "typescript"),
  path.join(desktopRoot, "node_modules", "typescript"),
].find((p) => fs.existsSync(p));
assert.ok(tsPath, "Missing typescript compiler in frontend/node_modules or desktop/node_modules");
const ts = require(tsPath);

const origLoad = Module._load;
const origExtTs = Module._extensions[".ts"];
Module._extensions[".ts"] = function compileTs(mod, filename) {
  const src = fs.readFileSync(filename, "utf8");
  const out = ts.transpileModule(src, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
    },
    fileName: filename,
  });
  mod._compile(out.outputText, filename);
};
Module._load = function patchedLoad(request, parent, isMain) {
  if (request === "electron") return {};
  return origLoad.call(this, request, parent, isMain);
};

let sp;
try {
  sp = require(path.join(desktopRoot, "main", "securityPolicy.ts"));
} finally {
  Module._load = origLoad;
  if (origExtTs) Module._extensions[".ts"] = origExtTs;
  else delete Module._extensions[".ts"];
}

const appOrigin = "app://quantpilot.local";
assert.equal(sp.APP_PROTOCOL_ORIGIN, appOrigin);
assert.equal(sp.LOCAL_SESSION_TOKEN_HEADER, "X-QuantPilot-Local-Token");

// Origin guard: allows exact app://quantpilot.local, rejects spoofed/external/empty/null origins
assert.equal(sp.isAppProtocolOrigin("app://quantpilot.local/stock/NVDA"), true);
assert.equal(sp.isTrustedIpcSender("app://quantpilot.local/stock/NVDA", appOrigin), true);
for (const badOrigin of [
  "https://evil.example",
  "app://evil.example/stock/NVDA",
  "app://quantpilot.local:9999/stock/NVDA",
  "http://127.0.0.1.evil.com",
  "file:///etc/passwd",
  "null",
  "",
  "   ",
]) {
  assert.equal(sp.isAppProtocolOrigin(badOrigin), false, `bad app origin ${badOrigin}`);
  assert.equal(sp.isTrustedIpcSender(badOrigin, appOrigin), false, `bad ipc sender ${badOrigin}`);
}

// Transparent X-QuantPilot-Local-Token injection: trusted app:// origin only, strips spoofed lowercase header
let beforeSendHandler = null;
const mockSession = {
  webRequest: {
    onBeforeSendHeaders(_filter, fn) {
      beforeSendHandler = fn;
    },
  },
};
const secretToken = "qp2-test_token-0123456789abcdef0123456789";
sp.attachLocalApiHeaderInjection(mockSession, {
  backendPort: 48123,
  localSessionToken: secretToken,
  uiOrigin: appOrigin,
});
assert.equal(typeof beforeSendHandler, "function");

let trustedRes = null;
beforeSendHandler(
  {
    url: "http://127.0.0.1:48123/api/v2/today/brief",
    requestHeaders: {
      Origin: appOrigin,
      "x-quantpilot-local-token": "spoofed_lowercase_token",
    },
  },
  (res) => {
    trustedRes = res;
  },
);
assert.equal(trustedRes.requestHeaders["X-QuantPilot-Local-Token"], secretToken);
assert.equal("x-quantpilot-local-token" in trustedRes.requestHeaders, false);

let untrustedOriginRes = null;
beforeSendHandler(
  {
    url: "http://127.0.0.1:48123/api/v2/today/brief",
    requestHeaders: {
      Origin: "https://evil.example",
      "X-QuantPilot-Local-Token": "attacker_injected",
    },
  },
  (res) => {
    untrustedOriginRes = res;
  },
);
assert.equal("X-QuantPilot-Local-Token" in untrustedOriginRes.requestHeaders, false);

let wrongPortRes = null;
beforeSendHandler(
  {
    url: "http://127.0.0.1:9999/api/v2/today/brief",
    requestHeaders: { Origin: appOrigin },
  },
  (res) => {
    wrongPortRes = res;
  },
);
assert.equal("X-QuantPilot-Local-Token" in wrongPortRes.requestHeaders, false);

// Fail-closed CSP & hardened webPreferences
const csp = sp.buildDesktopCspHeader({ isDev: false });
assert.ok(csp.includes("default-src 'self' app://quantpilot.local"));
assert.ok(csp.includes("object-src 'none'"));
assert.ok(csp.includes("frame-ancestors 'none'"));
assert.ok(csp.includes("base-uri 'self'"));
assert.equal(csp.includes("'unsafe-eval'"), false);

const prefs = sp.createHardenedWebPreferences("/app/preload/index.js");
assert.equal(prefs.nodeIntegration, false);
assert.equal(prefs.contextIsolation, true);
assert.equal(prefs.sandbox, true);
assert.equal(prefs.webSecurity, true);
assert.equal(prefs.webviewTag, false);

console.log("DESKTOP_SECURITY_POLICY_PROBE_OK");
""",
        encoding="utf-8",
    )

    run_res = subprocess.run(
        ["node", str(probe_js)],
        cwd=str(REPO_ROOT / "frontend"),
        env={**os.environ, "QP_REPO_ROOT": str(REPO_ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run_res.returncode == 0, run_res.stdout + run_res.stderr
    assert "DESKTOP_SECURITY_POLICY_PROBE_OK" in run_res.stdout

    # 3. Backend local_auth origin allowlist & >=32-char token floor (fail-closed)
    assert is_valid_loopback_origin("app://quantpilot.local") is True
    assert is_valid_loopback_origin("http://127.0.0.1:43123") is True
    for bad_origin in ("https://evil.example", "null", "", "   ", "http://127.0.0.1.evil.com"):
        assert is_valid_loopback_origin(bad_origin) is False

    valid_tok = "qp2-local_token-0123456789abcdef0123456789"
    verify_local_session_token(valid_tok, expected_token=valid_tok)
    for weak_tok in ("", "short", "x" * 31, "  " + "y" * 34 + "  "):
        with pytest.raises(QuantPilotHttpError) as exc_info:
            verify_local_session_token(weak_tok, expected_token=weak_tok)
        assert exc_info.value.status_code == 401
        assert exc_info.value.code == "LOCAL_SESSION_UNAUTHORIZED"

    # 4. Cloud mode with unconfigured INTERNAL_SERVICE_SECRET fails closed (401, never LOCAL_DEV)
    monkeypatch.setenv("RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    client = TestClient(main_mod.app)
    r_cloud = client.get("/api/settings/reachability")
    assert r_cloud.status_code == 401
    assert (r_cloud.json().get("detail") or {}).get("code") == "SERVICE_SECRET_NOT_CONFIGURED"


