"""S3/发布安全守卫：Git 跟踪的绝对路径软链必须让 security_scan 失败。

覆盖两种临时 git 仓库：
- 绝对路径软链（例如任意本机绝对目录，或 frontend/node_modules 指向本机）→ 失败；
- 相对路径软链 / 普通文件 → 通过（不误报）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _git(repo: Path, *args: str) -> None:
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "s3-guard@example.invalid")
    _git(repo, "config", "user.name", "S3 Guard Test")
    _git(repo, "config", "commit.gpgsign", "false")


def test_absolute_symlink_is_detected_and_scan_fails(tmp_path, capsys):
    from scripts import security_scan as sc

    repo = tmp_path / "repo"
    _init_repo(repo)
    (repo / "target.txt").write_text("internal target", encoding="utf-8")
    outside = tmp_path / "outside" / "personal-path.txt"
    outside.parent.mkdir(parents=True)
    outside.write_text("outside target", encoding="utf-8")
    nested = repo / "frontend" / "node_modules"
    nested.mkdir(parents=True)
    (nested / "personal-package").symlink_to(outside)
    (repo / "relative-link").symlink_to("target.txt")
    (repo / "normal.txt").write_text("normal file", encoding="utf-8")
    _git(repo, "add", "-A")

    findings = sc.scan_absolute_symlinks(repo)
    assert [item["path"] for item in findings] == ["frontend/node_modules/personal-package"]
    # Git for Windows stores the target with forward slashes.
    assert findings[0]["target"] == outside.as_posix()
    assert findings[0]["reason"] == "ABSOLUTE_SYMLINK_TARGET"

    rc = sc.main(repo, run_egress=False)
    err = capsys.readouterr().err
    assert rc == 1
    assert "frontend/node_modules/personal-package" in err
    assert "ABSOLUTE_SYMLINK_TARGET" in err
    assert "git rm --cached frontend/node_modules/personal-package" in err
    assert "保留本地" in err


def test_relative_symlink_and_normal_files_pass(tmp_path, capsys):
    from scripts import security_scan as sc

    repo = tmp_path / "repo_clean"
    _init_repo(repo)
    (repo / "target.txt").write_text("internal target", encoding="utf-8")
    (repo / "relative-link").symlink_to("target.txt")
    (repo / "normal.txt").write_text("normal file", encoding="utf-8")
    _git(repo, "add", "-A")

    assert sc.scan_absolute_symlinks(repo) == []
    rc = sc.main(repo, run_egress=False)
    assert rc == 0
    out = capsys.readouterr().out
    assert "Security scan passed" in out
    assert "0 issues found" in out


def test_broken_absolute_symlink_is_still_detected(tmp_path, capsys):
    from scripts import security_scan as sc

    repo = tmp_path / "repo_broken"
    _init_repo(repo)
    (repo / "broken-abs").symlink_to("/nonexistent/personal/path/for/s3-guard")
    _git(repo, "add", "-A")

    findings = sc.scan_absolute_symlinks(repo)
    assert [item["path"] for item in findings] == ["broken-abs"]
    assert sc.main(repo, run_egress=False) == 1
    assert "broken-abs" in capsys.readouterr().err


def test_current_repository_has_no_absolute_symlinks():
    from scripts import security_scan as sc

    assert sc.scan_absolute_symlinks(sc.REPO_ROOT) == []
