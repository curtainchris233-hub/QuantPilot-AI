"""Regression guards preventing Vercel `Command "cd frontend && npm ci" exited with 1` deployment failures.

Root cause documented from PR #45-#51:
- Vercel project `quantpilot-ai` uses Root Directory = `frontend`, so Vercel executes install/build
  commands while ALREADY inside `frontend/`.
- A stale root `vercel.json` (or `installCommand` containing `cd frontend`) causes Vercel to run
  `cd frontend && npm ci` from inside `frontend/`, failing immediately with exit code 1.
- Drift between `frontend/package.json` and `frontend/package-lock.json` or unpinned Node engines
  can also cause `npm ci` to fail during Vercel builds.
"""

from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_no_stale_root_vercel_json_conflicting_with_frontend_root():
    root_vercel = REPO_ROOT / "vercel.json"
    assert not root_vercel.exists(), (
        "Repository root `vercel.json` must NOT exist because Vercel Root Directory is `frontend`. "
        "Keep Vercel web config exclusively in `frontend/vercel.json` so `cd frontend && npm ci` never runs."
    )


def test_frontend_vercel_json_is_valid_and_never_runs_cd_frontend():
    fe_vercel = REPO_ROOT / "frontend" / "vercel.json"
    assert fe_vercel.is_file(), "Missing `frontend/vercel.json`"
    data = json.loads(fe_vercel.read_text(encoding="utf-8"))
    assert data.get("framework") == "nextjs"

    for key in ("installCommand", "buildCommand", "devCommand"):
        cmd = str(data.get(key) or "")
        assert "cd frontend" not in cmd, f"frontend/vercel.json `{key}` must not contain `cd frontend`: {cmd}"

    install_cmd = str(data.get("installCommand") or "")
    assert "npm ci" in install_cmd, "frontend/vercel.json should install cleanly from package-lock.json via `npm ci`"
    assert "outputDirectory" not in data or not str(data["outputDirectory"]).startswith("frontend/"), (
        "frontend/vercel.json outputDirectory must not prefix `frontend/` when Root Directory is `frontend`"
    )


def test_frontend_package_json_and_lockfile_are_in_sync_with_pinned_node22():
    pkg = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((REPO_ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))

    assert (pkg.get("engines") or {}).get("node") == "22.x", "Pin Node 22.x in frontend/package.json engines"
    assert pkg["version"] == lock["version"], (
        f"frontend/package.json version ({pkg['version']}) != package-lock.json version ({lock['version']})"
    )
    root_pkg = (lock.get("packages") or {}).get("") or {}
    assert root_pkg.get("version") == pkg["version"]
    assert root_pkg.get("dependencies") == pkg.get("dependencies"), (
        "frontend/package.json dependencies out of sync with package-lock.json — run `npm install --package-lock-only`"
    )
    assert root_pkg.get("devDependencies") == pkg.get("devDependencies"), (
        "frontend/package.json devDependencies out of sync with package-lock.json — run `npm install --package-lock-only`"
    )


def test_deploy_vercel_script_matches_frontend_root_layout():
    script_text = (REPO_ROOT / "scripts" / "deploy_vercel.sh").read_text(encoding="utf-8")
    assert "git archive \"$commit\" backend frontend |" in script_text
    assert "vercel.json |" not in script_text


def test_deploy_vercel_script_checks_new_public_routes_and_verifies_rollback():
    script_text = (REPO_ROOT / "scripts" / "deploy_vercel.sh").read_text(encoding="utf-8")
    assert "api/search?q=NVDA&limit=20" in script_text
    assert "api/securities/coverage?include_items=false" in script_text
    assert "api/backtest/run" in script_text
    assert "synthetic_results" in script_text
    assert "verify_rollback()" in script_text
    assert "Rollback verified: aliases restored and production health checks passed." in script_text


def test_frontend_vercel_crons_are_hobby_plan_daily_compliant():
    fe_vercel = REPO_ROOT / "frontend" / "vercel.json"
    data = json.loads(fe_vercel.read_text(encoding="utf-8"))
    crons = data.get("crons") or []
    assert len(crons) >= 1, "Expected daily `/api/cron/autopilot` cron in frontend/vercel.json"
    for item in crons:
        path = str(item.get("path") or "")
        sched = str(item.get("schedule") or "").strip()
        assert path.startswith("/api/"), f"Cron path must start with /api/: {path}"
        parts = sched.split()
        assert len(parts) == 5, f"Invalid 5-field cron expression: {sched}"
        # Vercel Hobby requires fixed minute and fixed hour (no `*`, `/`, or `,` in minute/hour)
        for idx, label in ((0, "minute"), (1, "hour")):
            assert parts[idx].isdigit(), (
                f"Vercel Hobby requires once-daily fixed {label} in frontend/vercel.json cron, got `{sched}`"
            )

