"""Mechanical guard for the product red line: brackets must be derived, never constants.

This exact defect occurred in `services/realtime_monitor.py`: a formal strategy signal
shipped `stop_loss = price * 0.94`, `target_1 = price * 1.13` and a hard-coded
`risk_reward_ratio = 2.15`. Numbers like that look like analysis but carry no evidence.
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCANNED_PACKAGES = ("services", "engine", "decision", "trend", "scoring", "trading")
GUARDED_KEYS = frozenset({"risk_reward_ratio", "stop_loss", "target_1", "target_2"})


def _iter_python_files():
    for package in SCANNED_PACKAGES:
        base = BACKEND_ROOT / package
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            yield path


def _numeric(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return not isinstance(node.value, bool)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return _numeric(node.operand)
    return False


_PRICE_WORDS = ("price", "px", "close", "open", "cost", "entry")


def _is_price_like(node: ast.AST) -> bool:
    name = ""
    if isinstance(node, ast.Name):
        name = node.id.lower()
    elif isinstance(node, ast.Attribute):
        name = node.attr.lower()
    return any(word in name for word in _PRICE_WORDS)


def _multiplies_price_by_constant(node: ast.AST) -> bool:
    """Catch `price * 0.94` / `avg_cost * 0.945` shapes, which a bare-literal check misses."""
    for sub in ast.walk(node):
        if not isinstance(sub, ast.BinOp) or not isinstance(sub.op, ast.Mult):
            continue
        left, right = sub.left, sub.right
        if (_is_price_like(left) and _numeric(right)) or (_is_price_like(right) and _numeric(left)):
            return True
    return False


def test_no_dict_literal_ships_a_constant_bracket():
    violations = []
    for path in _iter_python_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values):
                if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
                    continue
                if key.value not in GUARDED_KEYS:
                    continue
                if _numeric(value):
                    violations.append(
                        f"{path.relative_to(BACKEND_ROOT)}:{getattr(key, 'lineno', '?')} {key.value}=常量 {getattr(value, 'value', value)}"
                    )
                elif _multiplies_price_by_constant(value):
                    violations.append(
                        f"{path.relative_to(BACKEND_ROOT)}:{getattr(key, 'lineno', '?')} {key.value}=价格×常数"
                    )
    assert not violations, "常量冒充分析结果（必须由真实数据推导）:\n" + "\n".join(violations)


def test_realtime_monitor_uses_atr_for_formal_brackets():
    source = (BACKEND_ROOT / "services" / "realtime_monitor.py").read_text(encoding="utf-8")
    assert "quant_core.indicators import atr" in source
    assert "price * 0.94" not in source
    assert "price * 1.13" not in source
