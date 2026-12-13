"""Stage 1 Verification Suite — Single-Source Version Alignment (Bug 4) & Frozen-Safe Strategy Registry (Bug 5).

Covers:
  - Single-source VERSION (`2.0.0`) alignment across repo files, backend settings, sidecar CLI,
    PyInstaller spec, sidecar builder, desktop packaging workflow, SBOM, telemetry, and sync protocol
    (while preserving compatibility for `2.0.0+` and legacy `4.5.0` sync clients).
  - Tamper-evident build-time `strategy_code_manifest.json` generation, exact SHA-256 parity in
    simulated PyInstaller frozen mode (`inspect.getsource` -> `OSError`, no `.py` files on disk),
    and fail-closed tamper/unknown-class rejection.
  - A07 stale invalidation when `params`, `timeframe`, `bars_sha256`, `execution`, or tracked
    dependency code (`services/market_calendar.py`, `data_gateway/bar_validation.py`,
    `backtest/execution_model.py`) changes.
  - Canonical timeframe normalization (`1h`==`60m`, `4h`==`240m`, `1M`!=`1m`) and explicit
    `min_oos_trades_4h` frozen admission threshold.
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import math
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import pytest

from backtest.strategies import BaseStrategy, get_available_strategies
from config import settings
from database import SessionLocal, ensure_strategy_tables, init_db
from models.strategy_registry import (
    StrategyDriftEvent,
    StrategyExperiment,
    StrategyValidationReport,
    StrategyVersion,
)
from observability import telemetry
from schemas.sync import SyncHandshakeRequest
from strategy_lab import registry
from strategy_lab.registry import (
    CODE_HASH_MANIFEST_FILENAME,
    CODE_HASH_MANIFEST_SCHEMA,
    DEFAULT_FROZEN_THRESHOLDS,
    VALIDATION_DEPENDENCY_FILES,
    build_code_hash_manifest,
    clear_code_hash_caches,
    compute_params_hash,
    compute_strategy_code_hash,
    current_validation,
    get_or_create_strategy_version,
    load_verified_code_hash_manifest,
    normalize_strategy_timeframe,
    serialize_experiment,
    serialize_strategy_version,
    serialize_validation_report,
    validated_version,
    write_code_hash_manifest,
)
from strategy_lab.verifier import run_12_stage_validation
from sync.service import MIN_CLIENT_VERSION, SERVER_VERSION, compute_handshake

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
DESKTOP_ROOT = REPO_ROOT / "desktop"
FRONTEND_ROOT = REPO_ROOT / "frontend"


def _load_script_module(module_name: str, script_path: Path):
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_cyclical_trend_bars(n: int = 760, start: date = date(2022, 1, 3)) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    d = start
    p = 100.0
    for i in range(n):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        phase = i % 360
        if phase < 150:
            drift = 0.0014
        elif phase < 260:
            drift = 0.0000
        else:
            drift = -0.0009
        wave = 0.022 * math.sin(2.0 * math.pi * i / 16.0)
        prev_c = p
        p = max(15.0, prev_c * (1.0 + drift + wave))
        o = prev_c * (1.0 + 0.20 * (drift + wave))
        hi = max(o, p) * 1.006
        lo = min(o, p) * 0.994
        bars.append(
            {
                "date": d.isoformat(),
                "label": d.isoformat(),
                "open": round(o, 4),
                "high": round(hi, 4),
                "low": round(lo, 4),
                "close": round(p, 4),
                "volume": 5_000_000.0,
                "is_closed": True,
            }
        )
        d += timedelta(days=1)
    return bars


@pytest.fixture(autouse=True)
def _clean_stage1_strategy_tables():
    init_db()
    ensure_strategy_tables()
    clear_code_hash_caches()
    db = SessionLocal()
    try:
        db.query(StrategyValidationReport).delete()
        db.query(StrategyExperiment).delete()
        db.query(StrategyDriftEvent).delete()
        db.query(StrategyVersion).delete()
        db.commit()
    finally:
        db.close()
    yield
    clear_code_hash_caches()


def test_single_source_version_alignment_and_legacy_sync_compat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    version_file = REPO_ROOT / "VERSION"
    assert version_file.is_file()
    expected_version = version_file.read_text(encoding="utf-8").strip()
    assert expected_version == "2.0.0"

    # 1. Package & metadata files across desktop, frontend, backend
    desktop_pkg = json.loads((DESKTOP_ROOT / "package.json").read_text(encoding="utf-8"))
    assert desktop_pkg["version"] == expected_version

    desktop_meta = json.loads((DESKTOP_ROOT / "build" / "build-metadata.json").read_text(encoding="utf-8"))
    assert desktop_meta["version"] == expected_version

    runtime_cfg_src = (DESKTOP_ROOT / "main" / "runtimeConfig.ts").read_text(encoding="utf-8")
    m_rc = re.search(
        r"DEFAULT_UNSIGNED_BUILD_METADATA[\s\S]*?version:\s*\"([^\"]+)\"",
        runtime_cfg_src,
    )
    assert m_rc is not None and m_rc.group(1) == expected_version

    frontend_pkg = json.loads((FRONTEND_ROOT / "package.json").read_text(encoding="utf-8"))
    assert frontend_pkg["version"] == expected_version

    pyproject_data = tomllib.loads((BACKEND_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject_data["project"]["version"] == expected_version

    # 2. Backend runtime settings, telemetry, SBOM, packaging workflow & spec
    assert settings.APP_VERSION == expected_version
    assert telemetry._SERVICE_VERSION == expected_version

    sbom_mod = _load_script_module("stage1_generate_sbom", REPO_ROOT / "scripts" / "generate_sbom.py")
    sbom = sbom_mod.build_sbom()
    assert sbom["metadata"]["component"]["version"] == expected_version

    wf_src = (REPO_ROOT / ".github" / "workflows" / "desktop_packaging.yml").read_text(encoding="utf-8")
    assert 'Path("VERSION")' in wf_src
    assert '"version": "4.5.0"' not in wf_src

    spec_src = (BACKEND_ROOT / "quantpilot_local.spec").read_text(encoding="utf-8")
    assert '"quant_core"' in spec_src
    assert '"adapters"' in spec_src
    assert 'REPO_ROOT / "VERSION"' in spec_src
    assert "strategy_code_manifest.json" in spec_src

    # 3. Sidecar entrypoint --version in source mode + simulated frozen _MEIPASS mode
    sidecar_script = DESKTOP_ROOT / "scripts" / "sidecar_entrypoint.py"
    proc = subprocess.run(
        [sys.executable, str(sidecar_script), "--version"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    ver_json = json.loads(proc.stdout)
    assert ver_json["name"] == "quantpilot-local-api"
    assert ver_json["version"] == expected_version

    sidecar_mod = _load_script_module("stage1_sidecar_entrypoint", sidecar_script)
    frozen_meipass = tmp_path / "frozen_meipass"
    frozen_meipass.mkdir()
    (frozen_meipass / "VERSION").write_text(f"{expected_version}\n", encoding="utf-8")
    with monkeypatch.context() as mp:
        mp.setattr(sys, "frozen", True, raising=False)
        mp.setattr(sys, "_MEIPASS", str(frozen_meipass), raising=False)
        assert sidecar_mod._resolve_sidecar_version() == expected_version

    # 4. Sidecar builder manifest uses repo VERSION (not hardcoded 4.5.0)
    builder_mod = _load_script_module("stage1_build_python_sidecar", REPO_ROOT / "scripts" / "build_python_sidecar.py")
    assert builder_mod.read_repo_version() == expected_version
    mock_bundle = tmp_path / "dist" / "quantpilot-local-api"
    mock_bundle.mkdir(parents=True)
    mock_exe = mock_bundle / "quantpilot-local-api"
    mock_exe.write_bytes(b"mock-binary")
    written_manifest = builder_mod.write_checksums_and_manifest(
        bundle_dir=mock_bundle,
        manifest_out=tmp_path / "dist" / "sidecar-manifest.json",
        spec_info=builder_mod.validate_spec_file(BACKEND_ROOT / "quantpilot_local.spec"),
        exe_path=mock_exe,
    )
    assert written_manifest["version"] == expected_version

    # 5. Sync protocol reports 2.0.0 server_version with 2.0.0 minimum client floor
    assert SERVER_VERSION == expected_version
    assert MIN_CLIENT_VERSION == "2.0.0"
    assert SyncHandshakeRequest().client_version == expected_version

    hs_default = compute_handshake()
    assert hs_default["compatible"] is True
    assert hs_default["server_version"] == expected_version
    assert hs_default["client_version"] == expected_version
    assert hs_default["min_client_version"] == "2.0.0"
    assert hs_default["degraded_features"] == []

    hs_legacy = compute_handshake(client_version="4.5.0", schema_version="1.1", runtime_mode="local_research")
    assert hs_legacy["compatible"] is True
    assert hs_legacy["server_version"] == expected_version
    assert hs_legacy["client_version"] == "4.5.0"
    assert hs_legacy["min_client_version"] == "2.0.0"
    assert hs_legacy["degraded_features"] == []

    hs_old = compute_handshake(client_version="1.9.9", schema_version="1.1", runtime_mode="local_research")
    assert hs_old["compatible"] is False
    assert "client_upgrade_required" in hs_old["degraded_features"]


def test_frozen_code_hash_manifest_parity_and_tamper_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    catalog = get_available_strategies()
    assert len(catalog) >= 7
    assert "services/market_calendar.py" in VALIDATION_DEPENDENCY_FILES
    assert "data_gateway/bar_validation.py" in VALIDATION_DEPENDENCY_FILES

    # Compute ground-truth hashes in live source mode
    clear_code_hash_caches()
    source_hashes = {sid: compute_strategy_code_hash(meta["class"]) for sid, meta in catalog.items()}

    # Build and write manifest into an otherwise empty frozen runtime directory
    frozen_dir = tmp_path / "frozen_runtime"
    frozen_dir.mkdir()
    manifest_path = frozen_dir / CODE_HASH_MANIFEST_FILENAME
    manifest = write_code_hash_manifest(manifest_path)

    assert manifest["schema"] == CODE_HASH_MANIFEST_SCHEMA
    assert manifest["app_version"] == (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert len(manifest["manifest_sha256"]) == 64
    assert [item["path"] for item in manifest["dependency_files"]] == list(VALIDATION_DEPENDENCY_FILES)
    assert len(manifest["strategies"]) == len(catalog)

    # Simulate PyInstaller frozen runtime: no .py source files under root & inspect.getsource raises OSError
    def _blocked_getsource(_obj: Any) -> str:
        raise OSError("could not get source code in frozen binary")

    class _UnregisteredFrozenStrategy(BaseStrategy):
        def __init__(self, **kwargs: Any):
            super().__init__("Unregistered", kwargs)

        def generate_signals(self, df: pd.DataFrame) -> pd.Series:
            return pd.Series(0, index=df.index, dtype=int)

    with monkeypatch.context() as mp:
        mp.setattr(registry, "_backend_source_root", lambda: frozen_dir)
        mp.setattr(sys, "frozen", True, raising=False)
        mp.setattr(sys, "_MEIPASS", str(frozen_dir), raising=False)
        mp.setattr(inspect, "getsource", _blocked_getsource)
        clear_code_hash_caches()

        # 1. Every registered strategy returns the EXACT same SHA-256 code_hash as source mode
        for sid, meta in catalog.items():
            frozen_hash = compute_strategy_code_hash(meta["class"])
            assert frozen_hash == source_hashes[sid], f"Frozen hash mismatch for {sid}"

        # 2. get_or_create_strategy_version succeeds cleanly in simulated frozen mode
        ver = get_or_create_strategy_version(
            "rsi_reversion",
            params={"rsi_period": 14, "oversold": 30, "overbought": 70},
            timeframe="4h",
            target_symbol="NVDA",
        )
        assert ver["code_hash"] == source_hashes["rsi_reversion"]
        assert ver["timeframe"] == "4h"
        assert ver["frozen_thresholds"]["min_oos_trades_4h"] == 25

        # 3. Unknown strategy class fails closed (never falls back to constant hash)
        with pytest.raises(RuntimeError, match="not present in verified"):
            compute_strategy_code_hash(_UnregisteredFrozenStrategy)

        # 4. Tampering with strategy_code_manifest.json fails closed strictly!
        tampered = json.loads(manifest_path.read_text(encoding="utf-8"))
        first_cls_key = next(iter(tampered["strategies"]))
        orig_h = tampered["strategies"][first_cls_key]["code_hash"]
        tampered["strategies"][first_cls_key]["code_hash"] = ("0" if orig_h[0] != "0" else "1") + orig_h[1:]
        manifest_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")
        clear_code_hash_caches()

        with pytest.raises(RuntimeError, match="Tampered"):
            load_verified_code_hash_manifest()
        with pytest.raises(RuntimeError, match="Tampered"):
            compute_strategy_code_hash(catalog["rsi_reversion"]["class"])

        # 5. Missing manifest AND missing source files fails closed strictly!
        manifest_path.unlink()
        clear_code_hash_caches()
        assert load_verified_code_hash_manifest() is None
        with pytest.raises(RuntimeError, match="Unable to compute validation dependencies hash"):
            compute_strategy_code_hash(catalog["rsi_reversion"]["class"])


def test_a07_stale_invalidation_on_params_timeframe_bars_execution_and_dependency_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    bars = _make_cyclical_trend_bars(760)
    params = {"rsi_period": 8, "oversold": 34, "overbought": 66}
    rep = run_12_stage_validation(
        symbol="SPY",
        bars=bars,
        strategy_id="rsi_reversion",
        strategy_params=params,
        stop_loss_pct=0.08,
        take_profit_pct=0.20,
    )
    assert rep["overall_status"] == "VALIDATED"
    assert rep["core_10_passed"] is True
    vid = rep["strategy_version_id"]
    rid = rep["id"]

    with SessionLocal() as db:
        ver = db.get(StrategyVersion, vid)
        report = db.get(StrategyValidationReport, rid)
        exp = (
            db.query(StrategyExperiment)
            .filter_by(strategy_version_id=vid, experiment_type="FULL_12_STAGE")
            .order_by(StrategyExperiment.id.desc())
            .first()
        )
        assert ver is not None and report is not None and exp is not None
        assert current_validation(ver, report) is not None
        assert validated_version(ver, report) is True

        # 1. Params change -> STALE
        ver.params_json = json.dumps({"rsi_period": 10, "oversold": 34, "overbought": 66})
        assert current_validation(ver, report) is None
        assert serialize_validation_report(report)["overall_status"] == "STALE"
        assert serialize_strategy_version(ver, report)["validation_stale"] is True
        db.rollback()

        # 2. Timeframe change -> STALE
        ver.timeframe = "4h"
        assert current_validation(ver, report) is None
        assert serialize_validation_report(report)["overall_status"] == "STALE"
        db.rollback()

        # 3. bars_sha256 invalidation -> STALE (both report validation_inputs and experiment parity)
        stages = json.loads(report.stages_json)
        stages[0]["metrics"]["validation_inputs"]["bars_sha256"] = "short-invalid-hash"
        report.stages_json = json.dumps(stages)
        assert current_validation(ver, report) is None
        assert serialize_validation_report(report)["overall_status"] == "STALE"
        db.rollback()

        exp_summary = json.loads(exp.summary_json)
        exp_summary["validation_inputs"]["bars_sha256"] = "0" * 64
        exp.summary_json = json.dumps(exp_summary)
        assert serialize_experiment(exp)["status"] == "STALE"
        db.rollback()

        # 4. execution invalidation -> STALE (missing required key in report & drifted value in experiment)
        stages = json.loads(report.stages_json)
        stages[0]["metrics"]["validation_inputs"]["execution"].pop("slippage_pct")
        report.stages_json = json.dumps(stages)
        assert current_validation(ver, report) is None
        assert serialize_validation_report(report)["overall_status"] == "STALE"
        db.rollback()

        exp_summary = json.loads(exp.summary_json)
        exp_summary["validation_inputs"]["execution"]["slippage_pct"] = 0.01
        exp.summary_json = json.dumps(exp_summary)
        assert serialize_experiment(exp)["status"] == "STALE"
        db.rollback()

        # 5. Tracked code dependency changes (calendar, bar_validation, execution_model) -> STALE!
        mirrored_backend = tmp_path / "mirrored_backend"
        for rel_path in VALIDATION_DEPENDENCY_FILES:
            src_f = BACKEND_ROOT / rel_path
            dst_f = mirrored_backend / rel_path
            dst_f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_f, dst_f)

        with monkeypatch.context() as mp:
            mp.setattr(registry, "_backend_source_root", lambda: mirrored_backend)
            clear_code_hash_caches()
            # Unmodified copy matches exact original code_hash
            assert current_validation(ver, report) is not None
            assert serialize_validation_report(report)["overall_status"] == "VALIDATED"

            for dep_rel in (
                "services/market_calendar.py",
                "data_gateway/bar_validation.py",
                "backtest/execution_model.py",
            ):
                dep_file = mirrored_backend / dep_rel
                orig_text = dep_file.read_text(encoding="utf-8")
                dep_file.write_text(orig_text + "\n# simulated rule change\n", encoding="utf-8")
                clear_code_hash_caches()

                assert current_validation(ver, report) is None, f"Changing {dep_rel} must invalidate report"
                assert serialize_validation_report(report)["overall_status"] == "STALE"
                assert serialize_strategy_version(ver, report)["validation_stale"] is True
                assert validated_version(ver, report) is False

                dep_file.write_text(orig_text, encoding="utf-8")
                clear_code_hash_caches()
                assert current_validation(ver, report) is not None


def test_params_hash_timeframe_canonicalization_and_4h_threshold():
    assert DEFAULT_FROZEN_THRESHOLDS["min_oos_trades_4h"] == 25
    assert DEFAULT_FROZEN_THRESHOLDS["min_oos_trades_1d"] == 20
    assert DEFAULT_FROZEN_THRESHOLDS["min_oos_trades_60m"] == 30

    assert normalize_strategy_timeframe("1M") == "1mo"
    assert normalize_strategy_timeframe("1MO") == "1mo"
    assert normalize_strategy_timeframe("1Mo") == "1mo"
    assert normalize_strategy_timeframe("1mo") == "1mo"
    assert normalize_strategy_timeframe("1m") == "1m"
    assert normalize_strategy_timeframe("1h") == "60m"
    assert normalize_strategy_timeframe("60m") == "60m"
    assert normalize_strategy_timeframe("4h") == "4h"
    assert normalize_strategy_timeframe("240m") == "4h"
    assert normalize_strategy_timeframe("1w") == "1wk"
    assert normalize_strategy_timeframe("1wk") == "1wk"
    assert normalize_strategy_timeframe("1d") == "1d"

    p = {"rsi_period": 14, "oversold": 30, "overbought": 70}
    assert compute_params_hash(p, "4h") == compute_params_hash(p, "240m")
    assert compute_params_hash(p, "1h") == compute_params_hash(p, "60m")
    assert compute_params_hash(p, "1w") == compute_params_hash(p, "1wk")
    assert compute_params_hash(p, "1M") == compute_params_hash(p, "1MO") == compute_params_hash(p, "1Mo")
    assert compute_params_hash(p, "1M") != compute_params_hash(p, "1m")

    # Aliases share the exact same StrategyVersion row
    v_1h = get_or_create_strategy_version("rsi_reversion", params=p, timeframe="1h", target_symbol="NVDA")
    v_60m = get_or_create_strategy_version("rsi_reversion", params=p, timeframe="60m", target_symbol="NVDA")
    assert v_1h["id"] == v_60m["id"]
    assert v_1h["timeframe"] == "60m"
    assert v_1h["params_hash"] == v_60m["params_hash"]

    v_4h = get_or_create_strategy_version("rsi_reversion", params=p, timeframe="4h", target_symbol="NVDA")
    v_240m = get_or_create_strategy_version("rsi_reversion", params=p, timeframe="240m", target_symbol="NVDA")
    assert v_4h["id"] == v_240m["id"]
    assert v_4h["timeframe"] == "4h"
    assert v_4h["params_hash"] == v_240m["params_hash"]

    v_1M = get_or_create_strategy_version("rsi_reversion", params=p, timeframe="1M", target_symbol="NVDA")
    v_1m = get_or_create_strategy_version("rsi_reversion", params=p, timeframe="1m", target_symbol="NVDA")
    assert v_1M["id"] != v_1m["id"]
    assert v_1M["timeframe"] == "1mo"
    assert v_1m["timeframe"] == "1m"
