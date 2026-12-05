"""Shared source binding for QP-034 machine-readable audit evidence."""

from __future__ import annotations

import hashlib
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


BINDING_SCHEMA_VERSION = 1
SOURCE_PATHS = (
    "scripts/qp034_evidence.py",
    "scripts/qp034_quality_audit.py",
    "scripts/qp034_redact_evidence.py",
    "scripts/qp030_release_contract.py",
    "scripts/deploy_vercel.sh",
    "backend/backtest/gate.py",
    "backend/data_gateway/bar_validation.py",
    "backend/data_gateway/providers.py",
    "backend/data_gateway/symbols.py",
    "backend/data_gateway/upstream_adapters.py",
    "backend/data_gateway/volume_units.py",
    "backend/services/market_calendar.py",
    "backend/storage/local_market_store.py",
    "backend/tests/test_adapters.py",
    "backend/tests/test_qp030_release_contract.py",
    "backend/tests/test_qp_data_gateway_core.py",
    "backend/tests/test_qp034_evidence_redaction.py",
    "backend/tests/test_qp034_market_data_quality.py",
    "backend/tests/test_v45_m2_storage_jobs_hotspots.py",
)
_COMMIT_RE = re.compile(r"^[0-9a-f]{7,64}$")


def _digest_entries(entries: Iterable[tuple[str, bytes]]) -> str:
    digest = hashlib.sha256()
    digest.update(b"QP-034-SOURCE-BINDING-v1\0")
    for relative_path, payload in entries:
        path_bytes = relative_path.replace("\\", "/").encode("utf-8")
        digest.update(len(path_bytes).to_bytes(4, "big"))
        digest.update(path_bytes)
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return digest.hexdigest()


def source_digest_from_worktree(
    repo_root: Path,
    paths: Iterable[str] = SOURCE_PATHS,
) -> str:
    root = repo_root.resolve()
    entries = []
    for relative_path in paths:
        payload = (root / relative_path).read_bytes()
        entries.append((relative_path, payload))
    return _digest_entries(entries)


def source_digest_from_git_commit(
    repo_root: Path,
    commit: str,
    paths: Iterable[str] = SOURCE_PATHS,
) -> str:
    normalized_commit = str(commit or "").strip().lower()
    if not _COMMIT_RE.fullmatch(normalized_commit):
        raise ValueError("commit must be a 7-64 character hexadecimal git revision")
    root = repo_root.resolve()
    entries = []
    for relative_path in paths:
        result = subprocess.run(
            ["git", "-C", str(root), "show", f"{normalized_commit}:{relative_path}"],
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise ValueError(
                f"cannot read {relative_path} at commit {normalized_commit}: {detail}"
            )
        entries.append((relative_path, result.stdout))
    return _digest_entries(entries)


def _git_output(repo_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_root.resolve()), *args],
        capture_output=True,
        check=False,
        text=True,
    )
    if result.returncode != 0:
        raise ValueError((result.stderr or "git command failed").strip())
    return result.stdout.strip()


def source_files_clean(
    repo_root: Path,
    paths: Iterable[str] = SOURCE_PATHS,
) -> bool:
    root = repo_root.resolve()
    result = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--",
            *paths,
        ],
        capture_output=True,
        check=False,
        text=True,
    )
    return result.returncode == 0 and not result.stdout.strip()


def build_worktree_binding(
    repo_root: Path,
    *,
    release_commit: str | None = None,
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    root = repo_root.resolve()
    commit = str(release_commit or "").strip().lower()
    if not commit:
        try:
            commit = _git_output(root, "rev-parse", "HEAD").lower()
        except ValueError:
            commit = ""
    return {
        "schema_version": BINDING_SCHEMA_VERSION,
        "task": "QP-034",
        "release_commit": commit or None,
        "source_digest": source_digest_from_worktree(root),
        "source_paths": list(SOURCE_PATHS),
        "source_files_clean": source_files_clean(root),
        "generated_at_utc": generated_at_utc
        or datetime.now(timezone.utc).isoformat(),
    }
