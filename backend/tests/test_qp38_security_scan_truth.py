"""QP-038 security scan includes files that have not been staged yet."""

from __future__ import annotations

import subprocess

from scripts import security_scan


def test_security_scan_lists_tracked_and_untracked_non_ignored_files(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    (tmp_path / "tracked.txt").write_text("tracked\n", encoding="utf-8")
    (tmp_path / "untracked.txt").write_text("untracked\n", encoding="utf-8")
    (tmp_path / "ignored.txt").write_text("ignored\n", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.txt", ".gitignore"], cwd=tmp_path, check=True)

    names = {
        path.relative_to(tmp_path).as_posix()
        for path in security_scan.get_tracked_files(tmp_path)
    }

    assert names == {"tracked.txt", "untracked.txt", ".gitignore"}
