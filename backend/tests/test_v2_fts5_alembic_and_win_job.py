"""Tests for QuantPilot AI 2.0 ADR-03 & ADR-04 closure items:

1. SQLite FTS5 offline global search (`v2_global_search_fts`, `unicode61`,
   fingerprint-cached incremental sync, CJK hybrid recall, `< 15 ms` latency).
2. Alembic linear migration head (`0002_qp21_six_table_ledger_a09`), WAL-safe pre-migration
   backup + SHA-256 verification, `PRAGMA user_version == 210` fast-path no-op,
   downgrade/upgrade round-trip, and `QUANTPILOT_USER_DATA_DIR` resolution.
3. Native Windows Win32 Job Object 0-orphan guard (`WindowsJobObjectGuard`) on
   POSIX (safe no-op) and with a mocked Win32 `kernel32` (exact Win32 call &
   struct flag verification).
"""

from __future__ import annotations

import ctypes
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any, Dict, List, Tuple

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

import database
from models.market_manifest import ParquetSnapshotManifest
from security.win_job_object import (
    IO_COUNTERS,
    JOBOBJECT_BASIC_LIMIT_INFORMATION,
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    PROCESS_JOB_ASSIGN_ACCESS,
    PROCESS_SET_QUOTA,
    PROCESS_TERMINATE,
    WindowsJobObjectGuard,
)
from services.v2_workbench_service import (
    FTS5_TABLE_NAME,
    V2WorkbenchService,
    _ensure_and_sync_fts5_index,
    get_fts5_status,
)
from storage.local_market_store import LocalMarketStore

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


def _build_fts5_test_service(tmp_path: Path) -> Tuple[V2WorkbenchService, Any, Path]:
    db_path = tmp_path / "fts5_search_test.db"
    eng = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(eng, "connect")
    def _set_wal(dbapi_connection: Any, _connection_record: Any) -> None:
        cur = dbapi_connection.cursor()
        try:
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
        finally:
            cur.close()

    ParquetSnapshotManifest.__table__.create(bind=eng, checkfirst=True)
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS investment_hypotheses (
                    hypothesis_id TEXT PRIMARY KEY,
                    instrument_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    book_type TEXT NOT NULL,
                    thesis_markdown TEXT NOT NULL,
                    invalidation_rules_json TEXT NOT NULL,
                    evidence_refs_json TEXT NOT NULL,
                    frozen_judgment_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    expires_at_utc TEXT
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO investment_hypotheses (
                    hypothesis_id, instrument_id, symbol, book_type,
                    thesis_markdown, invalidation_rules_json, evidence_refs_json,
                    frozen_judgment_hash, status, created_at_utc, expires_at_utc
                ) VALUES (
                    'hyp_anet_800g', 'US:NYSE:ANET', 'ANET', 'RESEARCH_ONLY',
                    '800G Ethernet optical switch cycle supports gross margin expansion',
                    '[]', '[]', 'sha256_fts5_demo', 'ACTIVE', '2026-01-10T00:00:00Z', '2026-03-10T00:00:00Z'
                )
                """
            )
        )

    sf = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    store = LocalMarketStore(explicit_root=tmp_path / "market_parquet")
    svc = V2WorkbenchService(market_store=store, session_factory=sf, engine=eng)
    return svc, eng, db_path


# ---------------------------------------------------------------------------
# 1. SQLite FTS5 Offline Global Search Tests
# ---------------------------------------------------------------------------


def test_fts5_virtual_table_created_indexed_and_serves_sub_15ms_queries(tmp_path: Path) -> None:
    svc, eng, db_path = _build_fts5_test_service(tmp_path)
    try:
        # Warm initial index creation + sync
        first = svc.search_global(q="NVDA", limit=20)
        assert set(first.keys()) == {
            "query",
            "elapsed_ms",
            "offline_ready",
            "total_hits",
            "symbols",
            "themes",
            "strategies",
            "hypotheses",
            "commands",
        }
        assert first["symbols"][0]["symbol"] == "NVDA"
        assert any(t["slug"] == "ai_datacenter" for t in first["themes"])

        # Verify virtual table exists in SQLite sqlite_master as real FTS5
        status = svc.get_fts5_status()
        assert status["dialect"] == "sqlite"
        assert status["fts5_supported"] is True
        assert status["table_name"] == FTS5_TABLE_NAME
        assert status["table_exists"] is True
        assert status["indexed_rows"] > 80
        assert status["tokenizer"] == "unicode61"
        assert status["fingerprint"] is not None
        assert get_fts5_status(eng)["table_exists"] is True

        raw_conn = sqlite3.connect(str(db_path))
        try:
            ddl_row = raw_conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                (FTS5_TABLE_NAME,),
            ).fetchone()
            assert ddl_row is not None
            assert "using fts5" in str(ddl_row[0]).lower()

            # Direct FTS5 MATCH query timing (< 15 ms)
            t0 = time.perf_counter()
            direct_rows = raw_conn.execute(
                f"SELECT entity_type, entity_id FROM {FTS5_TABLE_NAME} "
                f"WHERE {FTS5_TABLE_NAME} MATCH ?",
                ('"nvda"*',),
            ).fetchall()
            direct_ms = (time.perf_counter() - t0) * 1000.0
            assert direct_ms < 15.0
            assert ("symbol", "NVDA") in direct_rows
            assert ("theme", "ai_datacenter") in direct_rows
        finally:
            raw_conn.close()

        # English ticker, theme, strategy, command, hypothesis & CJK queries all < 15 ms
        res_nvda = svc.search_global(q="NVDA")
        assert res_nvda["elapsed_ms"] < 15.0
        assert res_nvda["symbols"][0]["symbol"] == "NVDA"

        res_semi = svc.search_global(q="semiconductor")
        assert res_semi["elapsed_ms"] < 15.0
        assert any(t["slug"] == "semi_equipment" for t in res_semi["themes"])

        res_nuclear_zh = svc.search_global(q="核电")
        assert res_nuclear_zh["elapsed_ms"] < 15.0
        assert any(t["slug"] == "nuclear_grid" for t in res_nuclear_zh["themes"])
        assert any(s["symbol"] == "601985.SH" for s in res_nuclear_zh["symbols"])

        res_nvda_zh = svc.search_global(q="英伟达")
        assert res_nvda_zh["elapsed_ms"] < 15.0
        assert any(s["symbol"] == "NVDA" for s in res_nvda_zh["symbols"])

        res_mom_zh = svc.search_global(q="动量")
        assert res_mom_zh["elapsed_ms"] < 15.0
        strat_ids_zh = {s["family_id"] for s in res_mom_zh["strategies"]}
        assert "short_term_momentum" in strat_ids_zh
        assert "trend_following" in strat_ids_zh

        res_tsmom = svc.search_global(q="TSMOM")
        assert res_tsmom["elapsed_ms"] < 15.0
        assert any(s["family_id"] == "trend_following" for s in res_tsmom["strategies"])

        res_cmd = svc.search_global(q="backup")
        assert res_cmd["elapsed_ms"] < 15.0
        assert any(c["command_id"] == "cmd_backup" for c in res_cmd["commands"])

        res_hyp = svc.search_global(q="800G")
        assert res_hyp["elapsed_ms"] < 15.0
        assert any(h["hypothesis_id"] == "hyp_anet_800g" for h in res_hyp["hypotheses"])
    finally:
        eng.dispose()


def test_fts5_incremental_fingerprint_avoids_redundant_rebuilds_and_tracks_updates(tmp_path: Path) -> None:
    svc, eng, _db_path = _build_fts5_test_service(tmp_path)
    try:
        sample_syms = [
            {
                "entity_id": "NVDA",
                "title": "NVDA NVIDIA Corp. 英伟达",
                "subtitle": "Semiconductors 半导体 US",
                "keywords": "ywd ai_datacenter",
            }
        ]
        sample_themes = [
            {
                "entity_id": "nuclear_grid",
                "title": "核电、SMR 与高压电网扩容 Nuclear Energy",
                "subtitle": "无碳核电基荷",
                "keywords": "nuclear smr grid 核电",
            }
        ]
        with eng.begin() as conn:
            first_sync = _ensure_and_sync_fts5_index(conn, sample_syms, sample_themes, [], [], [])
            assert first_sync["ready"] is True
            assert first_sync["rebuilt"] is True
            assert first_sync["indexed_rows"] == 2

            # Repeat with identical docs -> zero rebuild
            t0 = time.perf_counter()
            second_sync = _ensure_and_sync_fts5_index(conn, sample_syms, sample_themes, [], [], [])
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert second_sync["ready"] is True
            assert second_sync["rebuilt"] is False
            assert second_sync["fingerprint"] == first_sync["fingerprint"]
            assert elapsed_ms < 5.0

            # Mutated docs -> fingerprint changes -> incremental refresh triggers
            updated_syms = sample_syms + [
                {
                    "entity_id": "TSM",
                    "title": "TSM Taiwan Semiconductor 台积电",
                    "subtitle": "Semiconductors 半导体 US",
                    "keywords": "tjd semi_equipment",
                }
            ]
            third_sync = _ensure_and_sync_fts5_index(conn, updated_syms, sample_themes, [], [], [])
            assert third_sync["ready"] is True
            assert third_sync["rebuilt"] is True
            assert third_sync["indexed_rows"] == 3
            assert third_sync["fingerprint"] != first_sync["fingerprint"]

        # End-to-end dynamic update through search_global when a new hypothesis is inserted
        before = svc.search_global(q="cobalt_unique_marker")
        assert before["hypotheses"] == []

        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO investment_hypotheses (
                        hypothesis_id, instrument_id, symbol, book_type,
                        thesis_markdown, invalidation_rules_json, evidence_refs_json,
                        frozen_judgment_hash, status, created_at_utc, expires_at_utc
                    ) VALUES (
                        'hyp_new_dynamic', 'US:NASDAQ:NVDA', 'NVDA', 'RESEARCH_ONLY',
                        'cobalt_unique_marker optical supply expansion',
                        '[]', '[]', 'sha256_fts5_dyn', 'ACTIVE', '2026-01-12T00:00:00Z', '2026-03-12T00:00:00Z'
                    )
                    """
                )
            )

        after = svc.search_global(q="cobalt_unique_marker")
        assert any(h["hypothesis_id"] == "hyp_new_dynamic" for h in after["hypotheses"])
    finally:
        eng.dispose()


# ---------------------------------------------------------------------------
# 2. Alembic Linear Migration Baseline + WAL Backup + user_version Fast-Path
# ---------------------------------------------------------------------------


def test_alembic_upgrade_safe_fresh_db_and_fast_path_noop(tmp_path: Path) -> None:
    db_file = tmp_path / "fresh_quantpilot_20.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    res1 = database.run_alembic_upgrade_safe(db_url=db_url, backup_dir=tmp_path / "backups")
    assert res1["upgraded"] is True
    assert res1["fast_path"] is False
    assert res1["user_version"] == 210
    assert res1["head_revision"] == "0002_qp21_six_table_ledger_a09"
    assert res1["backup_path"] is None
    assert res1["backup_sha256"] is None
    assert db_file.is_file()

    # Verify SQLite PRAGMA user_version, WAL mode, alembic_version, FTS5 & core tables
    conn = sqlite3.connect(str(db_file))
    try:
        uv = conn.execute("PRAGMA user_version").fetchone()[0]
        jmode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        tables = {
            str(r[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert uv == 210
        assert jmode == "wal"
        assert rev == "0002_qp21_six_table_ledger_a09"
        assert FTS5_TABLE_NAME in tables
        assert {
            "app_settings",
            "local_research_jobs",
            "parquet_snapshot_manifests",
            "broker_accounts",
            "engine_deployments",
            "ledger_fills",
            "v2_unified_signal_events",
        }.issubset(tables)
    finally:
        conn.close()

    # Second call hits PRAGMA user_version fast-path no-op
    t0 = time.perf_counter()
    res2 = database.run_alembic_upgrade_safe(db_url=db_url, backup_dir=tmp_path / "backups")
    fast_ms = (time.perf_counter() - t0) * 1000.0
    assert res2["upgraded"] is False
    assert res2["fast_path"] is True
    assert res2["user_version"] == 210
    assert res2["head_revision"] == "0002_qp21_six_table_ledger_a09"
    assert res2["backup_path"] is None
    assert res2["backup_sha256"] is None
    assert fast_ms < 20.0


def test_alembic_upgrade_safe_existing_db_creates_wal_backup_sha256_and_downgrade_roundtrip(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "existing_pre_alembic.db"
    backup_dir = tmp_path / "wal_backups"

    # Seed a pre-Alembic SQLite WAL DB (user_version == 0, existing table + row)
    raw = sqlite3.connect(str(db_file))
    try:
        raw.execute("PRAGMA journal_mode=WAL")
        raw.execute("CREATE TABLE legacy_notes (id INTEGER PRIMARY KEY, note TEXT NOT NULL)")
        raw.execute("INSERT INTO legacy_notes (note) VALUES ('keep-me-safe')")
        raw.commit()
    finally:
        raw.close()

    db_url = f"sqlite:///{db_file.as_posix()}"
    res = database.run_alembic_upgrade_safe(db_url=db_url, backup_dir=backup_dir)
    assert res["upgraded"] is True
    assert res["fast_path"] is False
    assert res["user_version"] == 210
    assert res["head_revision"] == "0002_qp21_six_table_ledger_a09"
    assert res["backup_path"] is not None
    assert res["backup_sha256"] is not None
    assert len(res["backup_sha256"]) == 64
    assert all(ch in "0123456789abcdef" for ch in res["backup_sha256"])

    bak_path = Path(res["backup_path"])
    assert bak_path.is_file()
    assert Path(f"{bak_path}.sha256").is_file()
    actual_sha = hashlib.sha256(bak_path.read_bytes()).hexdigest()
    assert actual_sha == res["backup_sha256"]

    # Backup passes SQLite integrity_check and preserves pre-migration row
    bak_conn = sqlite3.connect(str(bak_path))
    try:
        assert bak_conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert bak_conn.execute("SELECT note FROM legacy_notes").fetchone()[0] == "keep-me-safe"
    finally:
        bak_conn.close()

    # Upgraded DB preserves legacy row AND has FTS5 + user_version == 210
    live_conn = sqlite3.connect(str(db_file))
    try:
        assert live_conn.execute("SELECT note FROM legacy_notes").fetchone()[0] == "keep-me-safe"
        assert live_conn.execute("PRAGMA user_version").fetchone()[0] == 210
    finally:
        live_conn.close()

    # Downgrade -> base resets user_version to 0 and drops v2_global_search_fts cleanly
    cfg = AlembicConfig(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.attributes["database_url"] = db_url
    cfg.attributes["skip_logging_config"] = True
    alembic_command.downgrade(cfg, "base")

    down_conn = sqlite3.connect(str(db_file))
    try:
        assert down_conn.execute("PRAGMA user_version").fetchone()[0] == 0
        fts_row = down_conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (FTS5_TABLE_NAME,),
        ).fetchone()
        assert fts_row is None
    finally:
        down_conn.close()

    # Re-upgrade cleanly restores head & user_version == 210
    re_res = database.run_alembic_upgrade_safe(db_url=db_url, backup_dir=backup_dir)
    assert re_res["upgraded"] is True
    assert re_res["user_version"] == 210
    assert re_res["head_revision"] == "0002_qp21_six_table_ledger_a09"


def test_alembic_env_respects_quantpilot_user_data_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    user_dir = tmp_path / "qp_user_data"
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(user_dir))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    res = database.run_alembic_upgrade_safe()
    expected_db = user_dir / "state" / "quantpilot_local.db"
    assert expected_db.is_file()
    assert res["upgraded"] is True
    assert res["user_version"] == 210
    assert res["head_revision"] == "0002_qp21_six_table_ledger_a09"


# ---------------------------------------------------------------------------
# 3. Native Windows Win32 Job Object 0-Orphan Guard Tests
# ---------------------------------------------------------------------------


class _FakeKernel32:
    """In-memory mock of Win32 kernel32 Job Object & Process APIs."""

    def __init__(
        self,
        *,
        job_handle: int = 0x1001,
        proc_handle_base: int = 0x2000,
        set_info_ok: int = 1,
        assign_ok: int = 1,
        open_proc_ok: bool = True,
    ) -> None:
        self.job_handle = job_handle
        self.proc_handle_base = proc_handle_base
        self.set_info_ok = set_info_ok
        self.assign_ok = assign_ok
        self.open_proc_ok = open_proc_ok
        self.calls: List[Tuple[str, Tuple[Any, ...]]] = []
        self.captured_limit_flags: List[int] = []
        self.captured_info_sizes: List[int] = []
        self._proc_counter = 0

    def CreateJobObjectW(self, lp_job_attributes: Any, lp_name: Any) -> int:
        self.calls.append(("CreateJobObjectW", (lp_job_attributes, lp_name)))
        return self.job_handle

    def SetInformationJobObject(
        self,
        h_job: Any,
        info_class: int,
        lp_info_ptr: Any,
        info_length: int,
    ) -> int:
        info_obj = ctypes.cast(
            lp_info_ptr,
            ctypes.POINTER(JOBOBJECT_EXTENDED_LIMIT_INFORMATION),
        ).contents
        limit_flags = int(info_obj.BasicLimitInformation.LimitFlags)
        self.captured_limit_flags.append(limit_flags)
        self.captured_info_sizes.append(int(info_length))
        self.calls.append(
            ("SetInformationJobObject", (h_job, int(info_class), limit_flags, int(info_length)))
        )
        return self.set_info_ok

    def OpenProcess(self, dw_desired_access: int, b_inherit_handle: bool, dw_process_id: int) -> int:
        self.calls.append(
            ("OpenProcess", (int(dw_desired_access), bool(b_inherit_handle), int(dw_process_id)))
        )
        if not self.open_proc_ok:
            return 0
        self._proc_counter += 1
        return self.proc_handle_base + self._proc_counter

    def AssignProcessToJobObject(self, h_job: Any, h_process: Any) -> int:
        self.calls.append(("AssignProcessToJobObject", (h_job, h_process)))
        return self.assign_ok

    def CloseHandle(self, h_object: Any) -> int:
        self.calls.append(("CloseHandle", (h_object,)))
        return 1


def test_win32_job_object_structures_and_posix_noop() -> None:
    assert JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE == 0x2000
    assert JOB_OBJECT_EXTENDED_LIMIT_INFORMATION == 9
    assert PROCESS_JOB_ASSIGN_ACCESS == (PROCESS_SET_QUOTA | PROCESS_TERMINATE)
    assert ctypes.sizeof(IO_COUNTERS) == 48
    assert ctypes.sizeof(JOBOBJECT_BASIC_LIMIT_INFORMATION) in (48, 64)
    assert ctypes.sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION) in (112, 144)

    if sys.platform != "win32":
        guard = WindowsJobObjectGuard()
        assert guard.available is False
        assert guard.assign_pid(os.getpid()) is False
        assert guard.assigned_pids == set()
        guard.close()


def test_win32_job_object_guard_mocked_kernel32_exact_calls_and_lifecycle() -> None:
    fake_k32 = _FakeKernel32(job_handle=0x1001, proc_handle_base=0x2000)

    with WindowsJobObjectGuard(kernel32=fake_k32) as guard:
        assert guard.available is True
        assert guard.assign_pid(42424) is True
        assert guard.assign_pid(42425) is True
        assert guard.assigned_pids == {42424, 42425}
        assert guard.job_handle == 0x1001

    # Context exit closed the job handle; repeated close is idempotent & further assign returns False
    guard.close()
    assert guard.available is False
    assert guard.job_handle is None
    assert guard.assign_pid(42426) is False

    expected_sizeof = ctypes.sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION)
    assert fake_k32.captured_limit_flags == [JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE]
    assert fake_k32.captured_info_sizes == [expected_sizeof]
    assert fake_k32.calls == [
        ("CreateJobObjectW", (None, None)),
        (
            "SetInformationJobObject",
            (0x1001, 9, 0x2000, expected_sizeof),
        ),
        ("OpenProcess", (PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, 42424)),
        ("AssignProcessToJobObject", (0x1001, 0x2001)),
        ("CloseHandle", (0x2001,)),
        ("OpenProcess", (PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, 42425)),
        ("AssignProcessToJobObject", (0x1001, 0x2002)),
        ("CloseHandle", (0x2002,)),
        ("CloseHandle", (0x1001,)),
    ]


def test_win32_job_object_guard_error_cleanup_and_runner_wiring() -> None:
    # SetInformationJobObject failure closes job handle immediately
    fail_info_k32 = _FakeKernel32(job_handle=0x3001, set_info_ok=0)
    guard_fail = WindowsJobObjectGuard(kernel32=fail_info_k32)
    assert guard_fail.assign_pid(9001) is False
    assert guard_fail.job_handle is None
    assert ("CloseHandle", (0x3001,)) in fail_info_k32.calls

    # OpenProcess failure keeps job handle valid and returns False
    fail_open_k32 = _FakeKernel32(job_handle=0x4001, open_proc_ok=False)
    with WindowsJobObjectGuard(kernel32=fail_open_k32) as guard_open_fail:
        assert guard_open_fail.assign_pid(9002) is False
        assert guard_open_fail.job_handle == 0x4001
    assert ("CloseHandle", (0x4001,)) in fail_open_k32.calls

    # Verify runner.py and sidecar_entrypoint.py wire the Windows Job Object guard
    runner_src = (BACKEND_ROOT / "jobs" / "runner.py").read_text(encoding="utf-8")
    assert "assign_child_pid_to_job" in runner_src

    sidecar_src = (REPO_ROOT / "desktop" / "scripts" / "sidecar_entrypoint.py").read_text(
        encoding="utf-8"
    )
    assert "_init_windows_job_object_guard" in sidecar_src
    assert "assign_worker_pid_to_job" in sidecar_src
