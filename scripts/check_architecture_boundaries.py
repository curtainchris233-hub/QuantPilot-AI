#!/usr/bin/env python3
"""Keep portfolio fitting and Parquet writes in their respective backend owners."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
OPTIMIZER = "backend/quant_core/portfolio_optimizer.py"
STORE = "backend/storage/local_market_store.py"
OPTIMIZATION_EXPORTS = {"optimization", "moments", "prior", "RiskMeasure"}
WRITERS = {"write_parquet", "to_parquet", "_atomic_write_parquet"}

# The registry hashes validator.py into every existing strategy validation.
# Preserve only these original statements, once each, in the original helper.
VALIDATOR_IMPORTS = (
    "from skfolio import RiskMeasure",
    "from skfolio.moments import LedoitWolf",
    "from skfolio.optimization import HierarchicalRiskParity, MeanRisk, ObjectiveFunction, RiskBudgeting",
    "from skfolio.prior import EmpiricalPrior",
)


def _legacy_imports(path: str, tree: ast.Module) -> set[ast.ImportFrom]:
    if path == "backend/backtest/validator.py":
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "compute_ledoit_wolf_allocations":
                original = set(VALIDATOR_IMPORTS)
                allowed = set()
                for stmt in node.body:
                    if isinstance(stmt, ast.ImportFrom) and (line := ast.unparse(stmt)) in original:
                        allowed.add(stmt)
                        original.remove(line)
                return allowed
    return set()


def check_source(path: str, source: str) -> list[str]:
    """Check a repository-relative POSIX path without importing backend code."""
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        return [f"{path}:{exc.lineno or 1}: {exc.msg}"]

    legacy = _legacy_imports(path, tree)
    violations = []
    skfolio_names = set()
    writer_names = set(WRITERS)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)) or node in legacy:
            continue
        base = node.module if isinstance(node, ast.ImportFrom) and not node.level else None
        for alias in node.names:
            if isinstance(node, ast.ImportFrom) and alias.name in WRITERS:
                writer_names.add(alias.asname or alias.name)
            if isinstance(node, ast.Import) and alias.name == "skfolio":
                skfolio_names.add(alias.asname or alias.name)
            qualified = f"{base}.{alias.name}" if base else alias.name
            parts = qualified.split(".")
            if path != OPTIMIZER and len(parts) > 1 and parts[0] == "skfolio":
                if parts[1] in OPTIMIZATION_EXPORTS or parts[1] == "*":
                    violations.append(f"{path}:{node.lineno}: {qualified} 只能由 {OPTIMIZER} 导入")

    for node in ast.walk(tree):
        if path != OPTIMIZER and isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in skfolio_names and node.attr in OPTIMIZATION_EXPORTS:
                violations.append(f"{path}:{node.lineno}: skfolio.{node.attr} 只能由 {OPTIMIZER} 使用")
        if path == STORE or not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in WRITERS:
            name = func.attr
        elif isinstance(func, ast.Name) and func.id in writer_names:
            name = func.id
        else:
            continue
        violations.append(f"{path}:{node.lineno}: {name}() 必须通过 {STORE} 写入")
    return violations


def check_repository(root: Path) -> tuple[int, list[str]]:
    backend = root / "backend"
    count = 0
    violations = []
    for folder, dirs, files in os.walk(backend):
        dirs[:] = sorted(d for d in dirs if d not in {".venv", "__pycache__", "node_modules"})
        if Path(folder) == backend and "tests" in dirs:
            dirs.remove("tests")
        for filename in sorted(files):
            if filename.endswith(".py"):
                path = Path(folder) / filename
                count += 1
                violations.extend(check_source(path.relative_to(root).as_posix(), path.read_text("utf-8-sig")))
    if not count:
        violations.append("backend:1: 未找到可检查的 Python 源文件")
    return count, violations


def main(root: Path = REPO_ROOT) -> int:
    count, violations = check_repository(root)
    if violations:
        print(*violations, sep="\n", file=sys.stderr)
        return 1
    print(f"架构检查通过，已检查 {count} 个后端文件。组合优化仅保留回测验证原有导入例外，Parquet 写入无越界。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
