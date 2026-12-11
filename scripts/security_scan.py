#!/usr/bin/env python3
"""
Repository security and leak scanner for QuantPilot AI.

Scans all git-tracked files (`git ls-files`) for:
  1. Real API keys (`sk-...`, `ghp_...`, `re_...`, `xoxb-...`).
  2. Real Discord / PushPlus webhook URLs containing non-placeholder IDs/tokens.
  3. Hardcoded personal local OS paths (personal drive letters and user home directories).
  4. Git-tracked symlinks (mode 120000) whose target is an absolute path (starts with "/",
     a Windows drive letter, or a UNC path) — these would leak personal machine paths.

It also runs the AST-based data-egress boundary check so production modules
cannot add a new direct third-party network call outside reviewed provider
modules.  Tests and offline fixtures are excluded from that egress check.

Placeholder patterns (e.g., `your_`, `example`, `placeholder`, `<...>`) are
ignored to avoid false positives in templates and unit test fixtures.
Exits 0 on a clean pass and non-zero with exact `file:line` details on hits.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, NamedTuple, Pattern, Tuple

# Ensure UTF-8 console output on Windows as well as Linux/macOS.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parent.parent


class Rule(NamedTuple):
    name: str
    pattern: Pattern[str]


# Build path patterns dynamically so this file's own source does not contain
# literal hardcoded path strings that could self-trigger external scanners.
_WIN_DRIVE = "H"
_WIN_SYS_USERS = "C:" + r"[/\\]Users[/\\]"
_MAC_USERS = r"/Users/"

RULES: List[Rule] = [
    Rule(
        "openai_or_llm_key",
        re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{20,}"),
    ),
    Rule(
        "github_token",
        re.compile(r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{20,}"),
    ),
    Rule(
        "resend_api_key",
        re.compile(r"(?<![A-Za-z0-9_])re_[A-Za-z0-9_]{20,}"),
    ),
    Rule(
        "slack_bot_token",
        re.compile(r"(?<![A-Za-z0-9_])xox[baprs]-[0-9A-Za-z-]{10,}"),
    ),
    Rule(
        "discord_webhook_url",
        re.compile(
            r"https?://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/[0-9]{15,25}/[A-Za-z0-9_-]{20,}"
        ),
    ),
    Rule(
        "pushplus_webhook_url",
        re.compile(
            r"https?://(?:www\.)?pushplus\.plus/send(?:/|\?[^\s\"']*token=)[A-Za-z0-9_-]{16,}"
        ),
    ),
    Rule(
        "pushplus_token_literal",
        re.compile(r"PUSHPLUS_TOKEN\s*[:=]\s*[\"']?[A-Za-z0-9_-]{24,64}[\"']?"),
    ),
    Rule(
        "local_drive_path",
        re.compile(rf"(?<![A-Za-z0-9_]){_WIN_DRIVE}:[/\\][^\s\"'`<>]*"),
    ),
    Rule(
        "local_windows_users_path",
        re.compile(rf"(?i)(?<![A-Za-z0-9_]){_WIN_SYS_USERS}[^\s\"'`<>]+"),
    ),
    Rule(
        "local_macos_users_path",
        re.compile(rf"(?:^|[\s\"'=,(])(?:file://)?{_MAC_USERS}[A-Za-z0-9._-]+(?:/[^\s\"'`<>]*)?"),
    ),
]

PLACEHOLDER_SUBSTRINGS: Tuple[str, ...] = (
    "your_",
    "your-",
    "example",
    "placeholder",
    "dummy",
    "fake",
    "mock",
    "changeme",
    "replace_me",
    "sample",
    "xxxx",
    "<",
    ">",
)

PLACEHOLDER_WORD_RE = re.compile(
    r"(?:^|[_/-])(?:test_key|test_token|test_secret|test-key|test-token|test-secret)(?:[_/-]|$)",
    re.IGNORECASE,
)


def is_placeholder(matched_text: str, rel_path: str = "") -> bool:
    """Return True if the matched secret/path is clearly an example or test stub."""
    lower = matched_text.lower().strip()
    if any(marker in lower for marker in PLACEHOLDER_SUBSTRINGS):
        return True
    if PLACEHOLDER_WORD_RE.search(lower):
        return True
    # Synthetic unit-test canaries in backend/tests/ (not real provider credentials)
    if rel_path.startswith("backend/tests/") and any(
        marker in lower
        for marker in (
            "canary",
            "super-secret",
            "fallback-test",
            "connectivity",
            "leak-check",
            "live-secret-abcdef123456",
            "1234567890",
            "-veto-",
            "t319-",
            "t407-",
        )
    ):
        return True
    return False


def mask_match(text: str) -> str:
    """Mask sensitive tokens while keeping enough prefix/suffix for diagnostics."""
    cleaned = text.strip()
    if len(cleaned) <= 16:
        return cleaned
    return f"{cleaned[:8]}...{cleaned[-4:]}"


def get_tracked_files(repo_root: Path) -> List[Path]:
    """List git-tracked files using NUL separation for full UTF-8 filename safety."""
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "ls-files", "-z"],
        cwd=repo_root,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git ls-files failed: {err}")

    paths: List[Path] = []
    for raw in proc.stdout.split(b"\x00"):
        if not raw:
            continue
        rel = raw.decode("utf-8", errors="replace")
        full = repo_root / rel
        if full.is_file():
            paths.append(full)
    return paths


def scan_absolute_symlinks(repo_root: Path) -> List[dict]:
    """Return git-tracked symlinks (mode 120000) pointing at absolute targets.

    A symlink stored in git is a blob whose content is the target path. Absolute targets
    (e.g. ``/Users/me/...`` or ``C:\\Users\\...``) leak developer-local paths into the
    repository, including things like ``frontend/node_modules``.
    """
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "ls-files", "-s", "-z"],
        cwd=repo_root,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git ls-files -s failed: {err}")

    entries: List[Tuple[str, str]] = []
    for raw in proc.stdout.split(b"\x00"):
        if not raw:
            continue
        text = raw.decode("utf-8", errors="replace")
        meta, _, rel_path = text.partition("\t")
        fields = meta.split()
        if len(fields) < 2 or fields[0] != "120000":
            continue
        entries.append((rel_path, fields[1]))

    findings: List[dict] = []
    for rel_path, blob_sha in entries:
        blob = subprocess.run(
            ["git", "cat-file", "-p", blob_sha],
            cwd=repo_root,
            capture_output=True,
            check=False,
        )
        if blob.returncode != 0:
            findings.append(
                {
                    "path": rel_path,
                    "target": "<unreadable blob>",
                    "reason": "SYMLINK_BLOB_UNREADABLE",
                }
            )
            continue
        target = blob.stdout.decode("utf-8", errors="replace").split("\n", 1)[0]
        is_absolute = (
            target.startswith("/")
            or target.startswith("\\")
            or bool(re.match(r"^[A-Za-z]:[\\/]", target))
        )
        if is_absolute:
            findings.append({"path": rel_path, "target": target, "reason": "ABSOLUTE_SYMLINK_TARGET"})
    return findings


def is_binary_file(path: Path) -> bool:
    """Check initial bytes for NUL to avoid scanning binary assets."""
    try:
        with path.open("rb") as fh:
            chunk = fh.read(8192)
        return b"\x00" in chunk
    except OSError:
        return True


def scan_file(path: Path, repo_root: Path) -> Iterable[Tuple[str, int, str, str]]:
    """Yield (relative_path, line_number, rule_name, masked_hit) for a file."""
    if is_binary_file(path):
        return
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return

    for line_no, line in enumerate(text.splitlines(), start=1):
        for rule in RULES:
            for match in rule.pattern.finditer(line):
                hit = match.group(0)
                if is_placeholder(hit, rel):
                    continue
                yield (rel, line_no, rule.name, mask_match(hit))


def run_data_egress_check() -> int:
    """Run the AST data-egress gate without allowing it to be skipped silently."""
    script = REPO_ROOT / "scripts" / "check_data_egress.py"
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
    )
    stdout = proc.stdout.decode("utf-8", errors="replace").strip()
    stderr = proc.stderr.decode("utf-8", errors="replace").strip()
    if stdout:
        print(stdout)
    if stderr:
        print(stderr, file=sys.stderr)
    return int(proc.returncode)


def main(repo_root: Path = REPO_ROOT, *, run_egress: bool = True) -> int:
    try:
        files = get_tracked_files(repo_root)
        symlink_findings = scan_absolute_symlinks(repo_root)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    findings: List[Tuple[str, int, str, str]] = []
    for file_path in files:
        findings.extend(scan_file(file_path, repo_root))

    if findings or symlink_findings:
        print(
            f"Security scan FAILED with {len(findings) + len(symlink_findings)} finding(s):",
            file=sys.stderr,
        )
        for rel, line_no, rule_name, preview in findings:
            print(f"{rel}:{line_no}: [{rule_name}] {preview}", file=sys.stderr)
        for item in symlink_findings:
            print(
                f"{item['path']}: [{item['reason']}] symlink -> {item['target']}",
                file=sys.stderr,
            )
        if symlink_findings:
            print(
                "修复绝对路径软链（保留本地链接/文件，仅从 git 索引移除）：\n"
                + "\n".join(f"  git rm --cached {item['path']}" for item in symlink_findings)
                + "\n然后提交；本地文件不会被删除。",
                file=sys.stderr,
            )
        return 1

    print(f"Security scan passed: checked {len(files)} tracked file(s), 0 issues found.")
    if not run_egress:
        return 0
    egress_status = run_data_egress_check()
    if egress_status != 0:
        print("Security scan FAILED: data-egress boundary check did not pass.", file=sys.stderr)
        return egress_status if egress_status > 0 else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
