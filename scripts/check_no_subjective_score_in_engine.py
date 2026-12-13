#!/usr/bin/env python3
"""QuantPilot AI 2.0 ADR-09 Independent AST Guard: Zero Subjective Composite Score in Core Engine.

Enforces three hard invariants across the 2.0 evidence-driven decision architecture:
  1. All 2.0 core decision/engine Python modules (`backend/api/v2_*.py`,
     `backend/quant_engine/**/*.py`, `backend/strategy_spec/**/*.py`,
     `backend/factor_lab/**/*.py`, `backend/quant_core/**/*.py`,
     `backend/strategy_lab/universe_verifier.py`) have ZERO imports of legacy
     subjective scoring modules (`scoring`, `scoring.fusion`, `services.scoring`,
     `score_3d`, `score_6d`) and ZERO calls to subjective composite score functions
     (`compute_3d_score`, `compute_6d_score`, `evaluate_3d_score`,
     `compute_composite_score`).
  2. Legacy `backend/api/signals.py` unconditionally retires `/confirm-order`
     with HTTP `410`.
  3. All `frontend/src/pages/*.tsx` pages contain ZERO forbidden subjective
     composite score UI labels (`综合总分`, `3D总分`, `6D总分`, `6D综合评分`,
     `三维度综合分`).

Pure Python stdlib + `ast` (zero third-party runtime dependencies).
Exits 0 on pass and 1 with detailed violations on failure.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Iterable, List, Set, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_IMPORT_MODULES: Tuple[str, ...] = (
    "scoring",
    "scoring.fusion",
    "services.scoring",
    "score_3d",
    "score_6d",
)

FORBIDDEN_MODULE_SEGMENTS: Set[str] = {"score_3d", "score_6d"}

FORBIDDEN_CALL_NAMES: Set[str] = {
    "compute_3d_score",
    "compute_6d_score",
    "evaluate_3d_score",
    "compute_composite_score",
}

FORBIDDEN_FRONTEND_LABELS: Tuple[str, ...] = (
    "综合总分",
    "3D总分",
    "6D总分",
    "6D综合评分",
    "三维度综合分",
)

SKIP_DIR_NAMES: Set[str] = {"__pycache__", ".venv", "node_modules"}


def _normalize_module_name(module_name: str) -> str:
    cleaned = module_name.strip()
    if cleaned.startswith("backend."):
        return cleaned[len("backend.") :]
    return cleaned


def _is_forbidden_module(module_name: str) -> bool:
    norm = _normalize_module_name(module_name)
    if not norm:
        return False
    for forbidden in FORBIDDEN_IMPORT_MODULES:
        if norm == forbidden or norm.startswith(f"{forbidden}."):
            return True
    parts = [p for p in norm.split(".") if p]
    return any(part in FORBIDDEN_MODULE_SEGMENTS for part in parts)


def _iter_core_python_files(repo_root: Path) -> List[Path]:
    candidates: List[Path] = []
    api_dir = repo_root / "backend" / "api"
    if api_dir.is_dir():
        candidates.extend(sorted(api_dir.glob("v2_*.py")))

    for rel_dir in (
        "backend/quant_engine",
        "backend/strategy_spec",
        "backend/factor_lab",
        "backend/quant_core",
    ):
        base = repo_root / rel_dir
        if base.is_dir():
            for py_path in sorted(base.rglob("*.py")):
                if any(part in SKIP_DIR_NAMES for part in py_path.parts):
                    continue
                candidates.append(py_path)

    verifier_path = repo_root / "backend" / "strategy_lab" / "universe_verifier.py"
    if verifier_path.is_file():
        candidates.append(verifier_path)

    seen: Set[Path] = set()
    ordered: List[Path] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved not in seen and path.is_file():
            seen.add(resolved)
            ordered.append(path)
    return ordered


def _rel_display(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _audit_python_file(path: Path, repo_root: Path) -> List[str]:
    rel = _rel_display(path, repo_root)
    violations: List[str] = []
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        violations.append(f"[AST_SYNTAX] {rel}:{exc.lineno or 0}: failed to parse Python AST ({exc.msg})")
        return violations

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_forbidden_module(alias.name):
                    violations.append(
                        f"[FORBIDDEN_IMPORT] {rel}:{node.lineno}: forbidden import '{alias.name}'"
                    )
        elif isinstance(node, ast.ImportFrom):
            raw_mod = node.module or ""
            norm_mod = _normalize_module_name(raw_mod)
            mod_forbidden = _is_forbidden_module(raw_mod)
            if mod_forbidden:
                imported = ", ".join(alias.name for alias in node.names)
                violations.append(
                    f"[FORBIDDEN_IMPORT] {rel}:{node.lineno}: forbidden 'from {raw_mod} import {imported}'"
                )
            for alias in node.names:
                sym = alias.name
                if not mod_forbidden:
                    if (norm_mod == "" and sym == "scoring") or (
                        norm_mod == "services" and sym == "scoring"
                    ):
                        violations.append(
                            f"[FORBIDDEN_IMPORT] {rel}:{node.lineno}: forbidden import of '{sym}' from '{raw_mod or '.'}'"
                        )
                    elif sym in FORBIDDEN_MODULE_SEGMENTS:
                        violations.append(
                            f"[FORBIDDEN_IMPORT] {rel}:{node.lineno}: forbidden import of '{sym}' from '{raw_mod or '.'}'"
                        )
                if sym in FORBIDDEN_CALL_NAMES:
                    violations.append(
                        f"[FORBIDDEN_IMPORT] {rel}:{node.lineno}: forbidden subjective score symbol '{sym}'"
                    )
        elif isinstance(node, ast.Call):
            func = node.func
            call_name: str | None = None
            if isinstance(func, ast.Name):
                call_name = func.id
            elif isinstance(func, ast.Attribute):
                call_name = func.attr

            if call_name in FORBIDDEN_CALL_NAMES:
                violations.append(
                    f"[FORBIDDEN_CALL] {rel}:{node.lineno}: forbidden subjective score call '{call_name}(...)'"
                )
            elif call_name == "import_module" and node.args:
                first_arg = node.args[0]
                if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
                    if _is_forbidden_module(first_arg.value):
                        violations.append(
                            f"[FORBIDDEN_IMPORT] {rel}:{node.lineno}: forbidden dynamic import_module('{first_arg.value}')"
                        )
            elif call_name == "getattr" and len(node.args) >= 2:
                attr_arg = node.args[1]
                if isinstance(attr_arg, ast.Constant) and isinstance(attr_arg.value, str):
                    if attr_arg.value in FORBIDDEN_CALL_NAMES:
                        violations.append(
                            f"[FORBIDDEN_CALL] {rel}:{node.lineno}: forbidden dynamic getattr(..., '{attr_arg.value}')"
                        )

    return violations


def _decorator_targets_confirm_order(decorator: ast.expr) -> bool:
    if not isinstance(decorator, ast.Call):
        return False
    route_arg: ast.expr | None = None
    if decorator.args:
        route_arg = decorator.args[0]
    else:
        for kw in decorator.keywords:
            if kw.arg == "path":
                route_arg = kw.value
                break
    if isinstance(route_arg, ast.Constant) and isinstance(route_arg.value, str):
        route = route_arg.value.strip()
        return route == "/confirm-order" or route.endswith("/confirm-order")
    return False


def _is_http_410_expr(expr: ast.expr) -> bool:
    if isinstance(expr, ast.Constant) and expr.value == 410:
        return True
    if isinstance(expr, ast.Name) and expr.id == "HTTP_410_GONE":
        return True
    if isinstance(expr, ast.Attribute) and expr.attr == "HTTP_410_GONE":
        return True
    return False


def _is_raise_http_410(stmt: ast.stmt) -> bool:
    if not isinstance(stmt, ast.Raise) or not isinstance(stmt.exc, ast.Call):
        return False
    call = stmt.exc
    func = call.func
    is_http_exc = (isinstance(func, ast.Name) and func.id == "HTTPException") or (
        isinstance(func, ast.Attribute) and func.attr == "HTTPException"
    )
    if not is_http_exc:
        return False
    for kw in call.keywords:
        if kw.arg == "status_code" and _is_http_410_expr(kw.value):
            return True
    if call.args and _is_http_410_expr(call.args[0]):
        return True
    return False


def _audit_signals_confirm_order_retirement(repo_root: Path) -> List[str]:
    signals_path = repo_root / "backend" / "api" / "signals.py"
    rel = "backend/api/signals.py"
    if not signals_path.is_file():
        return [f"[SIGNALS_410_MISSING] {rel}: file missing; cannot verify HTTP 410 retirement on /confirm-order"]

    try:
        tree = ast.parse(signals_path.read_text(encoding="utf-8"), filename=rel)
    except SyntaxError as exc:
        return [f"[AST_SYNTAX] {rel}:{exc.lineno or 0}: failed to parse Python AST ({exc.msg})"]

    confirm_handlers: List[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if any(_decorator_targets_confirm_order(dec) for dec in node.decorator_list):
                confirm_handlers.append(node)

    if not confirm_handlers:
        return [f"[SIGNALS_410_MISSING] {rel}: no route handler decorated for '/confirm-order' found"]

    violations: List[str] = []
    for handler in confirm_handlers:
        found_unconditional_410 = False
        for stmt in handler.body:
            if isinstance(stmt, ast.Return):
                violations.append(
                    f"[SIGNALS_410_BYPASS] {rel}:{stmt.lineno}: '/confirm-order' handler '{handler.name}' returns before raising HTTP 410"
                )
                break
            if _is_raise_http_410(stmt):
                found_unconditional_410 = True
                break
        if not found_unconditional_410:
            violations.append(
                f"[SIGNALS_410_MISSING] {rel}:{handler.lineno}: '/confirm-order' handler '{handler.name}' must unconditionally raise HTTPException(status_code=410, ...)"
            )
    return violations


def _iter_frontend_page_files(repo_root: Path) -> Iterable[Path]:
    pages_dir = repo_root / "frontend" / "src" / "pages"
    if not pages_dir.is_dir():
        return []
    files: List[Path] = []
    for tsx_path in sorted(pages_dir.rglob("*.tsx")):
        if any(part in SKIP_DIR_NAMES or part == "__tests__" for part in tsx_path.parts):
            continue
        if tsx_path.name.endswith((".test.tsx", ".spec.tsx")):
            continue
        files.append(tsx_path)
    return files


def _audit_frontend_pages(repo_root: Path) -> List[str]:
    violations: List[str] = []
    for tsx_path in _iter_frontend_page_files(repo_root):
        rel = _rel_display(tsx_path, repo_root)
        text = tsx_path.read_text(encoding="utf-8", errors="ignore")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for label in FORBIDDEN_FRONTEND_LABELS:
                if label in line:
                    violations.append(
                        f"[FORBIDDEN_UI_LABEL] {rel}:{line_no}: forbidden subjective score label '{label}'"
                    )
    return violations


def audit_repository(repo_root: Path) -> List[str]:
    """Audit repository root for ADR-09 subjective composite score compliance.

    Returns a deterministic list of human-readable violation strings (empty means PASS).
    """
    root = Path(repo_root).resolve()
    violations: List[str] = []

    for py_path in _iter_core_python_files(root):
        violations.extend(_audit_python_file(py_path, root))

    violations.extend(_audit_signals_confirm_order_retirement(root))
    violations.extend(_audit_frontend_pages(root))
    return violations


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="ADR-09 independent AST guard: forbid subjective composite scores in 2.0 core engine and pages."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="Repository root directory to audit (defaults to current repository).",
    )
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    repo_root = args.repo_root.resolve()
    violations = audit_repository(repo_root)
    if violations:
        print(f"ADR-09 subjective score guard FAILED ({len(violations)} violation(s)):", file=sys.stderr)
        for item in violations:
            print(f"  ! {item}", file=sys.stderr)
        return 1

    py_count = len(_iter_core_python_files(repo_root))
    tsx_count = len(list(_iter_frontend_page_files(repo_root)))
    print(
        f"ADR-09 subjective score guard passed: {py_count} core engine Python file(s), "
        f"signals.py /confirm-order HTTP 410 verified, {tsx_count} frontend page(s) clean."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
