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

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "APP_VERSION=4.5.0" in env_example
    assert "RUNTIME_MODE=" in env_example
    assert "QUANTPILOT_USER_DATA_DIR=" in env_example
    assert "LOCAL_SESSION_TOKEN=" in env_example
    # Existing v4.4.0 health contract default preserved in Python config
    assert settings.APP_VERSION == "4.4.0"

    roadmap = (REPO_ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
    assert "Where QuantPilot AI Stands Today (`v4.3.0`)" not in roadmap
    assert "v4.5.0" in roadmap

    dossier_path = REPO_ROOT / "docs" / "V45_BASELINE_AND_BENCHMARKS.md"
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
    forbidden_calls = [
        ("POST", "/api/trading/orders/intent", {"symbol": "NVDA", "side": "BUY", "quantity": 10}),
        ("POST", "/api/trading/unlock-live", {"confirmation_phrase": "UNLOCK LIVE"}),
        ("POST", "/api/trading/kill-switch", {"active": True}),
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

    # Verify frontend settings REACHABLE fix and BFF Contract 1 wiring
    settings_tsx = (REPO_ROOT / "frontend" / "src" / "app" / "settings" / "page.tsx").read_text(encoding="utf-8")
    assert 'probe.status === "REACHABLE" || probe.status === "OK"' in settings_tsx
    assert "local_owner" in settings_tsx

    bff_route = (REPO_ROOT / "frontend" / "src" / "app" / "api" / "qp" / "[...path]" / "route.ts").read_text(encoding="utf-8")
    assert "X-QuantPilot-Local-Token" in bff_route
    assert "can_mutate_local_research" in bff_route
    assert "can_execute_live" in bff_route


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
