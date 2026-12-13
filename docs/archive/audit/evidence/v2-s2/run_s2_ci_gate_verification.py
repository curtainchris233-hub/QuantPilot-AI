#!/usr/bin/env python3
"""S2 CI-gate verification evidence (t38) — read-only.

Audits PR #80 / commit a2af309:
- gate commit numstat and per-file gate-block hash;
- PR diff boundaries (frontend/, docs/design/);
- gate condition unit checks;
- local runs with lake / QUANTPILOT_TEST_SIMULATE_NO_LAKE=1;
- clean-CI reproduction from `git archive` of a2af309^ (pre-gate) and a2af309 (post-gate);
- injected real failures (data test with lake; synthetic test without lake; canary outside gate).

Writes `s2_ci_gate_evidence.json`; no repository files/data are modified.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
BACKEND = REPO / "backend"
PY = str(BACKEND / ".venv" / "bin" / "python")
GATE = "a2af309"
PR_TIP = "a2af309"
PR_BASE = "9ee527f"
MERGE = "7e3402b"
TEST_FILES = [
    "tests/test_s2d_independent_verification.py",
    "tests/test_s2e_f1_independent_verification.py",
    "tests/test_s2e2_f1_reverification.py",
]
TMP = Path(tempfile.mkdtemp(prefix="t38_evidence_"))


def run(cmd: list[str] | str, cwd: Path, env: dict | None = None) -> dict:
    e = dict(os.environ)
    if env:
        e.update(env)
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=e,
        shell=isinstance(cmd, str),
        text=True,
        capture_output=True,
        timeout=900,
    )
    return {"exit": proc.returncode, "stdout": proc.stdout[-8000:], "stderr": proc.stderr[-4000:]}


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], text=True, capture_output=True, check=True).stdout


def pytest_counts(output: str) -> dict:
    m = re.search(r"(\d+) failed(?:, (\d+) passed)?", output)
    if m:
        return {"failed": int(m.group(1)), "passed": int(m.group(2) or 0)}
    m = re.search(r"(\d+) passed(?:, (\d+) skipped)?", output)
    if m:
        return {"passed": int(m.group(1)), "skipped": int(m.group(2) or 0)}
    m = re.search(r"(\d+) skipped", output)
    if m:
        return {"skipped": int(m.group(1))}
    return {}


def passed_names(output: str) -> list[str]:
    return sorted(
        line.split("PASSED ", 1)[1].split("::")[-1]
        for line in output.splitlines()
        if line.startswith("PASSED ")
    )


def gate_unit_checks() -> dict:
    import importlib.util

    path = BACKEND / "tests/test_s2d_independent_verification.py"
    spec = importlib.util.spec_from_file_location("t38_gate_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    out = {"real_lake": bool(mod._local_lake_available())}
    os.environ["QUANTPILOT_TEST_SIMULATE_NO_LAKE"] = "1"
    out["simulate_env"] = bool(mod._local_lake_available())
    os.environ.pop("QUANTPILOT_TEST_SIMULATE_NO_LAKE", None)
    real_db, real_root = mod._DB_PATH, mod._PARQUET_ROOT
    mod._DB_PATH = Path("/tmp/t38_missing.db")
    out["missing_db"] = bool(mod._local_lake_available())
    mod._DB_PATH = real_db
    mod._PARQUET_ROOT = Path("/tmp/t38_missing_parquet")
    out["missing_parquet"] = bool(mod._local_lake_available())
    mod._PARQUET_ROOT = real_root
    empty = TMP / "empty.db"
    con = sqlite3.connect(empty)
    con.execute("create table parquet_snapshot_manifests(id int)")
    con.execute("create table historical_bars(id int)")
    con.commit()
    con.close()
    mod._DB_PATH = empty
    out["empty_tables"] = bool(mod._local_lake_available())
    out["reason"] = str(mod.pytestmark.kwargs.get("reason"))
    return out


def main() -> None:
    evidence: dict = {
        "generated_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "pr": {
            "merge_commit": MERGE,
            "merge_parents": git("show", "--no-patch", "--format=%P", MERGE).strip().split(),
            "tip": PR_TIP,
            "gate_commit": GATE,
            "base_for_diff": PR_BASE,
        },
        "gate_commit_numstat": git("show", "--numstat", "--format=", GATE).strip().splitlines(),
        "gate_block_sha256_prefix": {},
        "pr_diff_files": sorted(git("diff", "--name-only", f"{PR_BASE}..{PR_TIP}").strip().splitlines()),
        "merge_first_parent_files": sorted(git("diff", "--name-only", f"{MERGE}^1..{MERGE}").strip().splitlines()),
        "merge_second_parent_files": sorted(git("diff", "--name-only", f"{MERGE}^2..{MERGE}").strip().splitlines()),
        "gate_unit_checks": gate_unit_checks(),
        "local_modes": {},
        "clean_ci": {},
        "injection": {},
        "assertion_integrity": {},
    }

    # gate block hash per file
    for rel in TEST_FILES:
        text = (BACKEND / rel).read_text(encoding="utf-8")
        m = re.search(r"_DB_PATH = .*?pytestmark = pytest\.mark\.skipif\(.*?\n\)\n", text, re.S)
        evidence["gate_block_sha256_prefix"][rel] = (
            hashlib.sha256(m.group(0).encode()).hexdigest()[:16] if m else "NOT_FOUND"
        )

    # PR boundary counts
    files = evidence["pr_diff_files"]
    evidence["pr_boundary_counts"] = {
        "frontend": sum(1 for f in files if f.startswith("frontend/")),
        "docs_design": sum(1 for f in files if f.startswith("docs/design/")),
        "total": len(files),
    }

    # assertion integrity
    gate_numstat = evidence["gate_commit_numstat"]
    evidence["assertion_integrity"] = {
        "gate_additions": sum(int(line.split("\t")[0]) for line in gate_numstat),
        "gate_deletions": sum(int(line.split("\t")[1]) for line in gate_numstat),
        "current_vs_tip_diff": git(
            "diff", PR_TIP, "--", *[f"backend/{rel}" for rel in TEST_FILES]
        ).strip(),
        "skip_occurrences_in_pr_diff": git("diff", f"{PR_BASE}..{PR_TIP}").count("pytestmark = pytest.mark.skipif("),
        "pytest_skip_in_test_bodies": sum(
            (BACKEND / rel).read_text(encoding="utf-8").count("pytest.skip(") for rel in TEST_FILES
        ),
        "xfail_occurrences": sum(
            (BACKEND / rel).read_text(encoding="utf-8").count("xfail") for rel in TEST_FILES
        ),
    }

    # local two modes
    evidence["local_modes"]["lake"] = run([PY, "-m", "pytest", *TEST_FILES, "--tb=no", "-rA"], BACKEND)
    evidence["local_modes"]["lake"]["counts"] = pytest_counts(evidence["local_modes"]["lake"]["stdout"])
    evidence["local_modes"]["no_lake"] = run(
        [PY, "-m", "pytest", *TEST_FILES, "--tb=no", "-rs"],
        BACKEND,
        {"QUANTPILOT_TEST_SIMULATE_NO_LAKE": "1"},
    )
    evidence["local_modes"]["no_lake"]["counts"] = pytest_counts(evidence["local_modes"]["no_lake"]["stdout"])
    evidence["local_modes"]["no_lake"]["skip_reason_present"] = "需要本机数据湖" in evidence["local_modes"]["no_lake"]["stdout"]

    # clean-CI reproduction from git archives
    for label, rev in (("pre_gate", f"{GATE}^"), ("post_gate", GATE)):
        dest = TMP / f"ci_{label}"
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            f"git -C {REPO} archive {rev} backend | tar -x -C {dest}",
            shell=True,
            check=True,
            capture_output=True,
        )
        res = run([PY, "-m", "pytest", *TEST_FILES, "--tb=no", "-rA"], dest / "backend")
        evidence["clean_ci"][label] = {
            "rev": rev,
            "exit": res["exit"],
            "counts": pytest_counts(res["stdout"]),
            "passed_names": passed_names(res["stdout"]),
            "failed_names": sorted(
                line.split("FAILED ", 1)[1].split("::")[-1]
                for line in res["stdout"].splitlines()
                if line.startswith("FAILED ")
            ),
            "tail": res["stdout"].splitlines()[-1] if res["stdout"].splitlines() else "",
        }

    # injection: (a) data test with lake, (b) synthetic test without lake, (c) canary outside gate
    plugin = TMP / "break_plugin.py"
    plugin.write_text(
        "def pytest_runtest_call(item):\n"
        "    if item.name in ('test_s2d_real_admission_matrix', 'test_s2d_counterexample_daily_as_4h_blocked'):\n"
        "        raise AssertionError('T38_INJECTED_REAL_FAILURE: gate must not hide this')\n",
        encoding="utf-8",
    )
    canary = TMP / "test_canary_failure.py"
    canary.write_text(
        "def test_deliberate_failure():\n"
        "    assert 1 == 2, 'T38_CANARY_REAL_FAILURE'\n",
        encoding="utf-8",
    )
    env_plugin = {"PYTHONPATH": str(TMP)}
    res = run(
        [PY, "-m", "pytest", "tests/test_s2d_independent_verification.py", "-p", "break_plugin",
         "-k", "test_s2d_real_admission_matrix", "--tb=line", "-rA"],
        BACKEND,
        env_plugin,
    )
    evidence["injection"]["data_test_with_lake"] = {
        "exit": res["exit"],
        "failed": "T38_INJECTED_REAL_FAILURE" in res["stdout"] or "T38_INJECTED_REAL_FAILURE" in res["stderr"],
        "counts": pytest_counts(res["stdout"]),
        "tail": [ln for ln in res["stdout"].splitlines() if ln.startswith(("FAILED", "1 failed", "1 passed"))][-2:],
    }
    res = run(
        [PY, "-m", "pytest", "tests/test_s2d_independent_verification.py", "-p", "break_plugin",
         "-k", "test_s2d_counterexample_daily_as_4h_blocked", "--tb=line", "-rA"],
        BACKEND,
        {**env_plugin, "QUANTPILOT_TEST_SIMULATE_NO_LAKE": "1"},
    )
    evidence["injection"]["synthetic_test_without_lake"] = {
        "exit": res["exit"],
        "swallowed_by_skip": res["exit"] == 0 and "skipped" in res["stdout"] and "T38_INJECTED_REAL_FAILURE" not in res["stdout"],
        "counts": pytest_counts(res["stdout"]),
        "tail": [ln for ln in res["stdout"].splitlines() if ln.startswith(("SKIPPED", "1 skipped", "1 failed"))][-2:],
    }
    res = run(
        [PY, "-m", "pytest", *TEST_FILES, str(canary), "--tb=line", "-q"],
        BACKEND,
        {"QUANTPILOT_TEST_SIMULATE_NO_LAKE": "1"},
    )
    evidence["injection"]["canary_outside_gate_without_lake"] = {
        "exit": res["exit"],
        "canary_failed": "T38_CANARY_REAL_FAILURE" in res["stdout"] or "T38_CANARY_REAL_FAILURE" in res["stderr"],
        "tail": res["stdout"].splitlines()[-1] if res["stdout"].splitlines() else "",
    }

    out = HERE / "s2_ci_gate_evidence.json"
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    shutil.rmtree(TMP, ignore_errors=True)
    print(json.dumps({
        "path": str(out),
        "pr_boundary": evidence["pr_boundary_counts"],
        "local": {k: v["counts"] for k, v in evidence["local_modes"].items()},
        "clean_ci": {k: v["counts"] for k, v in evidence["clean_ci"].items()},
        "injection": evidence["injection"],
        "gate_unit": evidence["gate_unit_checks"],
        "integrity": evidence["assertion_integrity"],
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
