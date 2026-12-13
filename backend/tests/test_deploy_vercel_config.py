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

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_no_stale_root_vercel_json_conflicting_with_frontend_root():
    root_vercel = REPO_ROOT / "vercel.json"
    assert not root_vercel.exists(), (
        "Repository root `vercel.json` must NOT exist because Vercel Root Directory is `frontend`. "
        "Keep Vercel web config exclusively in `frontend/vercel.json` so `cd frontend && npm ci` never runs."
    )


def test_frontend_vercel_json_is_valid_and_never_runs_cd_frontend():
    # QuantPilot AI 2.0 permanently retired 1.x Vercel/Next.js SaaS deployment in favor of a
    # local-first Vite 6 + React 19 static SPA bundled into the Electron 35 desktop shell.
    assert not (REPO_ROOT / "frontend" / "vercel.json").exists(), (
        "Retired 1.x `frontend/vercel.json` must NOT be reintroduced in QuantPilot AI 2.0"
    )
    assert not (REPO_ROOT / "frontend" / "next.config.mjs").exists(), (
        "Retired 1.x `frontend/next.config.mjs` must NOT be reintroduced in QuantPilot AI 2.0"
    )
    assert not (REPO_ROOT / "frontend" / "src" / "app").exists(), (
        "Retired 1.x Next.js App Router directory `frontend/src/app` must NOT exist in 2.0"
    )

    vite_cfg = (REPO_ROOT / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
    assert 'base: "./"' in vite_cfg
    assert 'outDir: "dist"' in vite_cfg
    assert 'host: "127.0.0.1"' in vite_cfg

    pkg = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    scripts = pkg.get("scripts") or {}
    assert scripts.get("build") == "vite build"
    assert "cd frontend" not in json.dumps(scripts)
    assert "next" not in (pkg.get("dependencies") or {})
    assert "vite" in (pkg.get("devDependencies") or {})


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
    # QuantPilot AI 2.0 retired 1.x Vercel Hobby crons and cloud cron GitHub workflows;
    # `.github/workflows/` must contain strictly `ci.yml` and `desktop_packaging.yml`.
    assert not (REPO_ROOT / "frontend" / "vercel.json").exists()
    assert not (REPO_ROOT / "frontend" / "src" / "app" / "api" / "cron").exists()

    wf_dir = REPO_ROOT / ".github" / "workflows"
    assert not (wf_dir / "quant_worker.yml").exists()
    assert not (wf_dir / "cron-daily-pipeline.yml").exists()
    wf_files = sorted(p.name for p in wf_dir.glob("*.yml"))
    assert wf_files == ["ci.yml", "desktop_packaging.yml"], (
        f"QuantPilot AI 2.0 must retain only ci.yml and desktop_packaging.yml, found: {wf_files}"
    )

    ci_doc = yaml.safe_load((wf_dir / "ci.yml").read_text(encoding="utf-8"))
    pkg_doc = yaml.safe_load((wf_dir / "desktop_packaging.yml").read_text(encoding="utf-8"))
    assert isinstance(ci_doc, dict) and "jobs" in ci_doc
    assert isinstance(pkg_doc, dict) and "jobs" in pkg_doc
    ci_triggers = ci_doc.get("on") or ci_doc.get(True) or {}
    assert "schedule" not in ci_triggers, "ci.yml must not reintroduce cloud cron schedules"

