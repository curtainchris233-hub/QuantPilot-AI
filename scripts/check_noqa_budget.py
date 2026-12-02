#!/usr/bin/env python3
"""QuantPilot AI — Backend `# noqa` Budget Ratchet (Playbook 3.2).

Locks production & total `# noqa` suppressions strictly at or below the measured
baseline so lint-suppression debt only decreases over time.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
NOQA_RE = re.compile(r"#\s*noqa\b")

MAX_PROD_NOQA = 282
MAX_TOTAL_NOQA = 308


def main() -> int:
    prod_count = 0
    test_count = 0
    for py_file in sorted(BACKEND_DIR.rglob("*.py")):
        if ".venv" in py_file.parts or "__pycache__" in py_file.parts:
            continue
        hits = len(NOQA_RE.findall(py_file.read_text(encoding="utf-8", errors="ignore")))
        if "tests" in py_file.parts:
            test_count += hits
        else:
            prod_count += hits

    total_count = prod_count + test_count
    if prod_count > MAX_PROD_NOQA or total_count > MAX_TOTAL_NOQA:
        print(
            f"NOQA BUDGET EXCEEDED: prod={prod_count} (max {MAX_PROD_NOQA}), "
            f"total={total_count} (max {MAX_TOTAL_NOQA}).",
            file=sys.stderr,
        )
        return 1

    print(
        f"noqa budget check passed: prod={prod_count}/{MAX_PROD_NOQA}, "
        f"tests={test_count}, total={total_count}/{MAX_TOTAL_NOQA}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
