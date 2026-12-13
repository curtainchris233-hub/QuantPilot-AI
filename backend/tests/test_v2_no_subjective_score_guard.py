"""Unit & negative-fixture tamper tests for ADR-09 independent AST guard
(`scripts/check_no_subjective_score_in_engine.py`).
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_no_subjective_score_in_engine.py"

CLEAN_SIGNALS_PY = """\
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/signals")


@router.post("/confirm-order")
def confirm_order():
    raise HTTPException(status_code=410, detail={"code": "ENDPOINT_RETIRED"})
"""


def _load_guard_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_no_subjective_score_in_engine", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed_clean_temp_repo(tmp_path: Path) -> Path:
    (tmp_path / "backend" / "api").mkdir(parents=True, exist_ok=True)
    (tmp_path / "backend" / "quant_engine").mkdir(parents=True, exist_ok=True)
    (tmp_path / "frontend" / "src" / "pages").mkdir(parents=True, exist_ok=True)
    (tmp_path / "backend" / "api" / "signals.py").write_text(CLEAN_SIGNALS_PY, encoding="utf-8")
    (tmp_path / "frontend" / "src" / "pages" / "CleanPage.tsx").write_text(
        "export default function CleanPage() { return <div>证据三元组</div>; }\n",
        encoding="utf-8",
    )
    return tmp_path


def test_adr09_guard_passes_on_real_repository() -> None:
    guard = _load_guard_module()
    violations = guard.audit_repository(REPO_ROOT)
    assert violations == [], f"Unexpected ADR-09 violations on real repository: {violations}"

    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, f"Guard CLI failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "passed" in proc.stdout.lower()


def test_negative_catches_forbidden_scoring_import_in_v2_api(tmp_path: Path) -> None:
    guard = _load_guard_module()
    repo = _seed_clean_temp_repo(tmp_path)
    assert guard.audit_repository(repo) == []

    fake_api = repo / "backend" / "api" / "v2_fake.py"
    fake_api.write_text(
        "from scoring.fusion import compute_3d_score\n\ndef route():\n    return compute_3d_score('NVDA')\n",
        encoding="utf-8",
    )

    violations = guard.audit_repository(repo)
    assert len(violations) >= 2
    joined = "\n".join(violations)
    assert "backend/api/v2_fake.py" in joined
    assert "scoring.fusion" in joined
    assert "compute_3d_score" in joined

    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--repo-root", str(repo)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 1
    assert "v2_fake.py" in proc.stderr


def test_negative_catches_forbidden_subjective_label_in_frontend_page(tmp_path: Path) -> None:
    guard = _load_guard_module()
    repo = _seed_clean_temp_repo(tmp_path)
    assert guard.audit_repository(repo) == []

    fake_page = repo / "frontend" / "src" / "pages" / "FakePage.tsx"
    fake_page.write_text(
        'export default function FakePage() {\n  return <section><h1>6D总分</h1></section>;\n}\n',
        encoding="utf-8",
    )

    violations = guard.audit_repository(repo)
    assert len(violations) == 1
    assert "frontend/src/pages/FakePage.tsx:2" in violations[0]
    assert "6D总分" in violations[0]


def test_negative_catches_forbidden_score_call_and_unretired_confirm_order(tmp_path: Path) -> None:
    guard = _load_guard_module()
    repo = _seed_clean_temp_repo(tmp_path)

    (repo / "backend" / "quant_engine" / "tampered_engine.py").write_text(
        "def eval_signal(x):\n    return compute_composite_score(x)\n",
        encoding="utf-8",
    )
    (repo / "backend" / "api" / "signals.py").write_text(
        'from fastapi import APIRouter\nrouter = APIRouter()\n\n@router.post("/confirm-order")\ndef confirm_order():\n    return {"ok": True}\n',
        encoding="utf-8",
    )

    violations = guard.audit_repository(repo)
    joined = "\n".join(violations)
    assert "compute_composite_score" in joined
    assert "SIGNALS_410" in joined
