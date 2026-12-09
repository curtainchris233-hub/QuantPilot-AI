#!/usr/bin/env python3
"""指标唯一真源闸门（W2 / 规范 §05「一个指标只有一份实现」）。

唯一允许的指标数学：
- 后端：backend/quant_core/indicators.py
- 前端：frontend/src/lib/indicators.ts

其它文件里出现 RSI/ATR 的滚动均值、真波幅、Wilder 平滑等公式即视为重复实现。
历史遗留（Cloudflare 边缘引擎）记录在基线里，只能减少不能增加：
新文件或计数上升都会让 CI 失败。

用法：
    python3 scripts/check_indicator_singletons.py            # 校验
    python3 scripts/check_indicator_singletons.py --update   # 只在确实减少时更新基线
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = REPO_ROOT / "scripts" / "indicator_singletons_baseline.json"

ALLOWED_FILES = {
    # 唯一真源
    "backend/quant_core/indicators.py",
    "frontend/src/lib/indicators.ts",
    # 独立复算脚本：按审计要求必须与业务实现分开写，不能共用公式。
    "scripts/verify_indicators_independent.py",
}

SCAN_ROOTS = ("backend", "frontend", "scripts")
SKIP_DIRS = {"node_modules", ".venv", "__pycache__", ".next", "cf-assets", "test-results", "playwright-report", "e2e"}
SKIP_NAME_HINTS = ("test_", ".test.", ".spec.", "generated/")

PATTERNS = (
    r"\bavgGain\b",
    r"\bavgLoss\b",
    r"\bavg_gain\b",
    r"\bavg_loss\b",
    r"\btrSum\b",
    r"\btr_sum\b",
    r"\btrueRange\b",
    r"\btrue_range\b",
    r"ewm\s*\(\s*alpha\s*=",
    r"def\s+(rsi|atr|sma|ema|macd|bollinger)\s*\(",
)
COMPILED = [re.compile(p) for p in PATTERNS]


def _iter_files():
    for root in SCAN_ROOTS:
        base = REPO_ROOT / root
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.is_dir():
                continue
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel in ALLOWED_FILES:
                continue
            if any(hint in rel for hint in SKIP_NAME_HINTS):
                continue
            if path.suffix not in (".py", ".mjs", ".ts", ".tsx", ".js"):
                continue
            yield path, rel


INDICATOR_FUNCTION_NAMES = frozenset({"rsi", "atr", "sma", "ema", "macd", "bollinger", "bollinger_bands"})
#: 交易统计里也会出现 avg_loss（平均亏损额），它是指标伪阳性，因此 Python 只按
#: 明确的指标函数名、真波幅与 Wilder 平滑判定；JS/TS 才按 avgGain/trSum 这类命名判定。
PY_MATH_IDENTIFIERS = frozenset({"tr_sum", "true_range"})
JS_MATH_IDENTIFIERS = frozenset(
    {"avg_gain", "avg_loss", "avgGain", "avgLoss", "tr_sum", "trSum", "true_range", "trueRange"}
)


def _count_python_ast(source: str) -> int:
    """Count executable occurrences only.

    Docstrings and comments used to match the plain-text regex, which inflated the debt
    ledger and hid which files actually compute their own math.
    """
    import ast

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return 0
    hits = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in INDICATOR_FUNCTION_NAMES:
                hits += 1
        elif isinstance(node, ast.Name):
            if node.id in PY_MATH_IDENTIFIERS:
                hits += 1
        elif isinstance(node, ast.Attribute):
            if node.attr in PY_MATH_IDENTIFIERS:
                hits += 1
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "ewm":
                for keyword in node.keywords:
                    if keyword.arg == "alpha":
                        hits += 1
                        break
    return hits


def _strip_js_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"(?m)//.*$", "", source)


def scan() -> dict[str, int]:
    counts: dict[str, int] = {}
    for path, rel in _iter_files():
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if path.suffix == ".py":
            hits = _count_python_ast(text)
        else:
            cleaned = _strip_js_comments(text)
            hits = 0
            for pattern in COMPILED:
                for match in pattern.findall(cleaned):
                    token = match if isinstance(match, str) else "".join(match)
                    if token in JS_MATH_IDENTIFIERS or token in INDICATOR_FUNCTION_NAMES or token == "":
                        hits += 1
                    elif pattern.pattern.startswith("ewm") or pattern.pattern.startswith("def"):
                        hits += 1
        if hits:
            counts[rel] = hits
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="指标唯一真源闸门")
    parser.add_argument("--update", action="store_true", help="记录基线（只允许减少）")
    parser.add_argument("--bootstrap", action="store_true", help="首次建立基线（仅在建立台账时使用）")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    current = scan()
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8")) if BASELINE_PATH.exists() else {}

    if args.bootstrap:
        BASELINE_PATH.write_text(
            json.dumps(dict(sorted(current.items())), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"基线已建立：{len(current)} 个历史遗留文件、{sum(current.values())} 处公式")
        return 0

    if args.update:
        regressions = {k: v for k, v in current.items() if v > int(baseline.get(k, 0)) and k not in baseline}
        if regressions:
            print("拒绝写入基线：以下是新增的重复实现，必须先删除或迁到唯一真源：")
            for path, hits in sorted(regressions.items()):
                print(f"  + {path}: {hits}")
            return 1
        merged = {k: min(int(baseline.get(k, v)), v) for k, v in current.items() if v}
        BASELINE_PATH.write_text(json.dumps(dict(sorted(merged.items())), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"基线已更新：{len(merged)} 个文件")
        return 0

    problems: list[str] = []
    for path, hits in sorted(current.items()):
        allowed = int(baseline.get(path, 0))
        if path not in baseline:
            problems.append(f"新增重复实现：{path}（{hits} 处）→ 请迁到 quant_core/indicators.py 或 src/lib/indicators.ts")
        elif hits > allowed:
            problems.append(f"重复实现变多：{path} {allowed} → {hits}（只允许减少）")

    removed = [path for path in baseline if path not in current]
    for path in removed:
        print(f"已消失：{path}（记得用 --update 收紧基线）")

    if problems:
        print("指标唯一真源校验未通过：")
        for item in problems:
            print("  ! " + item)
        return 1

    total = sum(current.values())
    print(
        f"指标唯一真源校验通过：{len(current)} 个历史遗留文件、{total} 处公式；"
        f"基线 {sum(int(v) for v in baseline.values())} 处，只减不增。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
