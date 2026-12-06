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
import os
import shutil
import subprocess
import sys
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
    assert "qp030_release_contract.py" in script_text
    assert "health-gate" in script_text
    assert "verify_rollback()" in script_text
    assert "Rollback verified: aliases, health and anonymous data contract restored" in script_text
    assert "Rollback verified: aliases, health and QP-030 data contract restored." in script_text
    assert "qp034-gate" in script_text
    assert "--require-identity" in script_text
    assert "QP-034 is not release-ready" in script_text
    assert "QP-030 is PARTIAL or incomplete; production release is blocked" in script_text
    assert "conditionally released" not in script_text
    assert 'if [[ "$qp030_exit" -eq 2 ]]; then' in script_text
    assert "PARTIAL is not releasable" in script_text
    assert "Production must be rolled back." in script_text
    assert "QP030_ADMIN_SESSION_COOKIE" in script_text
    assert "QP030_ADMIN_SERVICE_SECRET" not in script_text
    assert (
        'if [[ -n "${QP030_ADMIN_SESSION_COOKIE:-}" '
        '&& "$QP030_ADMIN_SESSION_COOKIE" != *=* ]]'
    ) in script_text
    assert 'artifact_root="${QP030_ARTIFACT_DIR:' in script_text
    assert 'qp030_before="$artifact_root/qp030-before.json"' in script_text
    assert 'qp030_after="$artifact_root/qp030-after-$attempt.json"' in script_text
    assert 'release-summary.json' in script_text
    assert 'failure-summary.json' in script_text
    promote_index = script_text.index('if vercel promote "$new_engine"')
    final_main_check_index = script_text.rindex(
        "check_release_commit",
        0,
        promote_index,
    )
    assert final_main_check_index < promote_index
    assert "staging/qp030-" not in script_text
    workflow_text = (
        REPO_ROOT / ".github" / "workflows" / "ci.yml"
    ).read_text(encoding="utf-8")
    assert "fetch-depth: 0" in workflow_text
    assert (
        "QP030_ADMIN_SESSION_COOKIE: ${{ secrets.QP030_ADMIN_SESSION_COOKIE }}"
        in workflow_text
    )
    assert "qp030-release-evidence-${{ github.run_id }}" in workflow_text
    assert "${{ runner.temp }}/qp030-release-artifacts-*" in workflow_text


def test_deploy_script_stops_before_vercel_when_qp034_gate_fails(tmp_path):
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    marker = tmp_path / "vercel-called"
    commit = "a" * 40
    digest = "b" * 64
    real_git = shutil.which("git")
    assert real_git
    real_python = sys.executable
    (shim_dir / "git").write_text(
        f"""#!/bin/sh
if [ "$1" = "rev-parse" ]; then
  printf '%s\\n' "{commit}"
  exit 0
fi
if [ "$1" = "ls-tree" ]; then
  printf 'tree\\n'
  exit 0
fi
exec "{real_git}" "$@"
""",
        encoding="utf-8",
    )
    (shim_dir / "gh").write_text(
        f"""#!/bin/sh
printf '%s\\n' "{commit}"
""",
        encoding="utf-8",
    )
    (shim_dir / "python3").write_text(
        f"""#!/bin/sh
case "$*" in
  *qp034-source-digest*)
    printf '%s\\n' "{digest}"
    exit 0
    ;;
  *qp034-gate*)
    exec "{real_python}" "$@"
    ;;
esac
exec "{real_python}" "$@"
""",
        encoding="utf-8",
    )
    (shim_dir / "vercel").write_text(
        f"""#!/bin/sh
printf 'called\\n' > "{marker}"
exit 0
""",
        encoding="utf-8",
    )
    for name in ("git", "gh", "python3", "vercel"):
        (shim_dir / name).chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{shim_dir}:{os.environ['PATH']}",
        "GITHUB_REPOSITORY": "owner/repo",
        "VERCEL_TELEMETRY_DISABLED": "1",
    }
    env["VERCEL_" + "TOKEN"] = "test-token"
    env["GH_" + "TOKEN"] = "test-token"
    env["QP030_ADMIN_SESSION_" + "COOKIE"] = "session=test"
    result = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "deploy_vercel.sh")],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "QP-034 is not release-ready" in (
        result.stdout + result.stderr
    )
    assert "authorized_rows_minimum" in result.stderr
    assert "volume_unit_matrix" in result.stderr
    assert "four_hour_formal_acceptance" in result.stderr
    assert not marker.exists()


def test_deploy_script_does_not_require_an_admin_session_cookie_before_gates(
    tmp_path,
):
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    commit = "a" * 40
    (shim_dir / "git").write_text(
        f"""#!/bin/sh
if [ "$1" = "rev-parse" ]; then
  printf '%s\\n' "{commit}"
  exit 0
fi
exit 1
""",
        encoding="utf-8",
    )
    (shim_dir / "gh").write_text(
        "#!/bin/sh\nprintf '%s\\n' 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'\n",
        encoding="utf-8",
    )
    for name in ("git", "gh"):
        (shim_dir / name).chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{shim_dir}:{os.environ['PATH']}",
        "GITHUB_REPOSITORY": "owner/repo",
    }
    env["VERCEL_" + "TOKEN"] = "test-token"
    env["GH_" + "TOKEN"] = "test-token"
    env.pop("QP030_ADMIN_SESSION_" + "COOKIE", None)

    result = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "deploy_vercel.sh")],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "QP030_ADMIN_SESSION_COOKIE is not set" in result.stdout
    assert "A newer main commit is available" in result.stdout
    assert "Production was not updated" in result.stdout
    assert "Set the QP030_ADMIN_SESSION_COOKIE Actions secret" not in result.stderr


def test_deploy_job_cannot_appear_green_without_publish_credentials():
    workflow_text = (
        REPO_ROOT / ".github" / "workflows" / "ci.yml"
    ).read_text(encoding="utf-8")
    assert "Production deployment requires the VERCEL_TOKEN Actions secret" in workflow_text
    assert "refusing to report a successful deploy without publishing" in workflow_text
    assert "exit 1" in workflow_text


def test_hosted_workflows_are_explicitly_opt_in():
    import yaml

    workflows = REPO_ROOT / ".github" / "workflows"
    ci = yaml.safe_load((workflows / "ci.yml").read_text(encoding="utf-8"))
    dispatch_inputs = ci[True]["workflow_dispatch"]["inputs"]
    assert dispatch_inputs["publish_legacy_cloud"]["default"] is False
    condition = ci["jobs"]["deploy"]["if"]
    assert "github.event_name == 'workflow_dispatch'" in condition
    assert "inputs.publish_legacy_cloud == true" in condition
    assert "inputs.update_visual_baselines != true" in condition
    assert "github.event_name == 'push'" not in condition
    worker = yaml.safe_load((workflows / "quant_worker.yml").read_text(encoding="utf-8"))
    assert worker["jobs"]["run-quant-worker"]["if"] == "${{ vars.QP_ENABLE_HOSTED_WORKER == 'true' }}"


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

