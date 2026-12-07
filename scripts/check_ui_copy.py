#!/usr/bin/env python3
"""QuantPilot AI — CI UI Copy Guard (Section 3.3 of Unified Remediation Playbook).

Scans user-facing frontend TSX files under `frontend/src/app`, `frontend/src/components`,
and `frontend/src/features` to prevent internal engineering jargon, raw backend enums,
CLI commands, internal pool/theme keys, and raw snake_case financial identifiers from
leaking back into ordinary investor screens.

Exit code:
  0 — Zero prohibited terms detected.
  1 — One or more violations found (prints exact file:line:rule).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = (
    REPO_ROOT / "frontend" / "src" / "app",
    REPO_ROOT / "frontend" / "src" / "components",
    REPO_ROOT / "frontend" / "src" / "features",
)

# Files/subtrees explicitly designated as L3 Engineering Diagnostics / Admin Ops forms
# where provider/system diagnostics strings may legitimately appear in collapsed drawers.
DIAGNOSTIC_ALLOWLIST_SUFFIXES = (
    "SystemReliabilityCard.tsx",
    "DataSourceCatalogCard.tsx",
)

# Line-level suppression comment for intentional code comparisons / test IDs / internal constants
ALLOW_COMMENT = "ui-copy-ok"

# Patterns that must NEVER appear in user-facing UI TSX text/labels
BANNED_LITERAL_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("CLI_COMMAND", re.compile(r"worker\s+--mode"), "Remove developer CLI command from UI"),
    ("SERVERLESS_JARGON", re.compile(r"Serverless-Safe"), "Replace 'Serverless-Safe' with plain Chinese"),
    ("MULTI_SCHOOL_JURY", re.compile(r"Multi-School\s+Jury", re.I), "Replace 'Multi-School Jury' with '多维度规则综合评估'"),
    ("SSE_STREAM_JARGON", re.compile(r"SSE\s*实时流"), "Replace 'SSE 实时流' with '行情自动更新中'"),
    ("FERNET_JARGON", re.compile(r"Fernet\s*(静态加密|密文|加密)"), "Replace 'Fernet 加密' with '已加密安全保存'"),
    ("RESEND_SANDBOX_ADDR", re.compile(r"onboarding@resend\.dev"), "Replace raw 'onboarding@resend.dev' with '默认测试发件地址'"),
    ("SINGLE_STOCK_OLD_COPY", re.compile(r"单标回测"), "Use unified '单股深度回测'"),
    ("FREEZE_OLD_COPY", re.compile(r"冻结当前判断"), "Use unified '记下当前判断'"),
    ("REPO_FACT_JARGON", re.compile(r"按当前仓库事实"), "Replace internal phrasing '按当前仓库事实' with natural user copy"),
    ("BFF_API_JARGON", re.compile(r"BFF\s*(?:→|->)\s*API"), "Replace 'BFF → API' engineering jargon with plain Chinese"),
    ("FAKE_INTRADAY_JARGON", re.compile(r"绝不以日线冒充"), "Replace defensive engineering copy '绝不以日线冒充' with plain Chinese"),
]

VISIBLE_ENUM_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "RAW_VIRTUAL_ENUM",
        re.compile(r"\bVIRTUAL_(?:FILLED|REJECTED|PENDING)\b"),
        "Use labelExecutionStatusZh() instead of raw VIRTUAL_* enum",
    ),
    (
        "RAW_POOL_KEY",
        re.compile(r"\bpool:(?:US|CN|HK|CRYPTO|ALL|GLOBAL)\b"),
        "Use labelUniversePoolZh() instead of raw pool:* key in visible copy",
    ),
    (
        "RAW_THEME_KEY",
        re.compile(r"\btheme:[a-z][a-z0-9_]+\b"),
        "Use labelThemeZh() instead of raw theme:* key in visible copy",
    ),
    (
        "RAW_FIN_METRIC_KEY",
        re.compile(r"\b(?:revenue_growth_yoy|fcf_to_revenue|max_adv_pct)\b"),
        "Use labelMetricKeyZh() instead of raw snake_case metric identifier in visible text",
    ),
    (
        "MEASURED_V2",
        re.compile(r"\bmeasured_v2\b"),
        "Replace 'measured_v2' with '内置综合评分体系' in visible copy",
    ),
]


def is_probably_code_line(line: str, match_start: int) -> bool:
    """Return True if the match sits inside a TS expression/prop value rather than visible JSX copy."""
    stripped = line.strip()
    if stripped.startswith("//") or stripped.startswith("*") or stripped.startswith("/*"):
        return True
    if stripped.startswith("import ") or stripped.startswith("export type "):
        return True
    prefix = line[:match_start]
    # Explicit JSX text node `> ... pool:US` or parenthesized Chinese label `（pool:US）`
    if re.search(r"[（(]\s*$", prefix) or re.search(r"[\u4e00-\u9fff]\s*$", prefix):
        return False
    # Check if immediately inside an attribute value like value="pool:US" or key="pool:US"
    if re.search(
        r"""(?:value|defaultValue|id|key|data-testid|universe_ref|status|mode|name|htmlFor)\s*[:=]\s*["'][^"']*$""",
        prefix,
    ):
        return True
    if re.search(r"""(?:===|!==|==|!=|case)\s*["'][^"']*$""", prefix):
        return True
    if re.search(r"""(?:useState|setUniverseRef|setPool|setStatus|fetchQuantAnalysisRadar)\s*(?:<[^>]+>)?\s*\([^)]*$""", prefix):
        return True
    if re.search(r"""\b(?:const|let|type|interface)\b""", prefix) and ":" in prefix and not re.search(r"[\u4e00-\u9fff]", line):
        return True
    # Object property key like `"pool:US": "美股核心池"` or `{ ...p, max_adv_pct: e.target.value }`
    after_pos = line[match_start:]
    if re.match(r"""^[a-zA-Z0-9_:]+\s*["']?\s*:""", after_pos) and not re.search(r"(?<!=)>[^<]*$", prefix):
        return True
    # Property access like `policy.max_adv_pct` or `d.revenue_growth_yoy`
    if prefix.endswith(".") or prefix.endswith("?."):
        return True
    # URL query string like `?universe_ref=pool:US`
    if re.search(r"""[?&][a-zA-Z0-9_]+=$""", prefix):
        return True
    # String inside fallback `|| "pool:US"` / `?? "pool:US"`
    if re.search(r"""(?:\|\||\?\?)\s*["']$""", prefix):
        return True
    return False


def scan_file(path: Path) -> list[tuple[str, int, str, str]]:
    violations: list[tuple[str, int, str, str]] = []
    rel = path.relative_to(REPO_ROOT).as_posix()
    if any(rel.endswith(suf) for suf in DIAGNOSTIC_ALLOWLIST_SUFFIXES):
        return violations

    text = path.read_text(encoding="utf-8", errors="ignore")
    for lineno, line in enumerate(text.splitlines(), start=1):
        if ALLOW_COMMENT in line:
            continue
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*"):
            continue

        for rule_id, pat, advice in BANNED_LITERAL_RULES:
            if pat.search(line):
                violations.append((rel, lineno, rule_id, f"{advice} | {stripped[:110]}"))

        for rule_id, pat, advice in VISIBLE_ENUM_RULES:
            for m in pat.finditer(line):
                if not is_probably_code_line(line, m.start()):
                    violations.append((rel, lineno, rule_id, f"{advice} | {stripped[:110]}"))
                    break
    return violations


def main() -> int:
    all_violations: list[tuple[str, int, str, str]] = []
    scanned = 0
    for root in SCAN_DIRS:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.tsx")):
            if "/api/" in path.as_posix():
                continue
            scanned += 1
            all_violations.extend(scan_file(path))

    if all_violations:
        print(f"UI copy check FAILED: {len(all_violations)} violation(s) across {scanned} TSX file(s):\n")
        for rel, lineno, rule_id, msg in all_violations:
            print(f"  {rel}:{lineno} [{rule_id}] {msg}")
        return 1

    print(f"UI copy check passed: scanned {scanned} TSX file(s), 0 prohibited jargon hits.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
