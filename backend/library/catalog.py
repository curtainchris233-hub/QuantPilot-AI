"""File-based curated Strategy & Indicator Library loader (`v5.0`).

Scans `backend/library/strategies/` (`.py` Strategy V2 + `.json` declarative DSL)
and `backend/library/indicators/` (`.py` Indicator V2) directly from disk with
deterministic ordering and zero database seed mutation.
"""

from __future__ import annotations

import ast
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.param_parser import compute_code_hash, parse_param_headers

LIBRARY_ROOT = Path(__file__).resolve().parent
STRATEGIES_DIR = LIBRARY_ROOT / "strategies"
INDICATORS_DIR = LIBRARY_ROOT / "indicators"
INDICATOR_APPLICABLE_MARKETS = ["US", "HK", "CN", "CRYPTO"]
INDICATOR_SUPPORTED_INTERVALS = ["1d", "4h", "60m"]


def _extract_python_doc_and_meta(code: str, fallback_name: str) -> Dict[str, Any]:
    """Parse module docstring and top-level metadata constants without executing code."""
    name_zh = fallback_name
    summary_plain_zh = ""
    category = "trend"
    suitable_market = "全市场（美股 / 港股 / A 股 / 加密）"
    risk_note_zh = "震荡市可能出现反复假突破，建议结合止损与仓位上限控制风险。"

    try:
        tree = ast.parse(code, mode="exec")
        doc = ast.get_docstring(tree) or ""
        lines = [ln.strip() for ln in doc.splitlines() if ln.strip()]
        if lines:
            name_zh = lines[0]
            summary_plain_zh = " ".join(lines[1:3]) if len(lines) > 1 else lines[0]
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                key = stmt.targets[0].id
                if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                    val = stmt.value.value.strip()
                    if key in ("STRATEGY_NAME", "INDICATOR_NAME"):
                        name_zh = val
                    elif key in ("STRATEGY_SUMMARY", "INDICATOR_DESC"):
                        summary_plain_zh = val
                    elif key in ("STRATEGY_CATEGORY", "INDICATOR_CATEGORY"):
                        category = val
                    elif key == "SUITABLE_MARKET":
                        suitable_market = val
                    elif key == "RISK_NOTE":
                        risk_note_zh = val
    except SyntaxError:
        pass

    return {
        "name_zh": name_zh,
        "summary_plain_zh": summary_plain_zh or name_zh,
        "category": category,
        "suitable_market": suitable_market,
        "risk_note_zh": risk_note_zh,
    }


@lru_cache(maxsize=4)
def list_library_items(kind: str = "all") -> Dict[str, Any]:
    """Return all curated strategy and indicator templates with parsed `# @param` schemas."""
    strategies: List[Dict[str, Any]] = []
    indicators: List[Dict[str, Any]] = []

    if kind in ("all", "strategy", "strategies") and STRATEGIES_DIR.is_dir():
        for path in sorted(STRATEGIES_DIR.iterdir()):
            if path.name.startswith("_"):
                continue
            if path.suffix == ".py":
                code = path.read_text(encoding="utf-8")
                meta = _extract_python_doc_and_meta(code, path.stem)
                params = parse_param_headers(code)
                strategies.append(
                    {
                        "id": path.stem,
                        "kind": "strategy_v2",
                        "format": "python",
                        "filename": path.name,
                        "code_hash": compute_code_hash(code),
                        "name_zh": meta["name_zh"],
                        "summary_plain_zh": meta["summary_plain_zh"],
                        "category": meta["category"],
                        "suitable_market": meta["suitable_market"],
                        "risk_note_zh": meta["risk_note_zh"],
                        "params": [p.to_dict() for p in params],
                        "source_code": code,
                    }
                )
            elif path.suffix == ".json":
                raw = path.read_text(encoding="utf-8")
                obj = json.loads(raw)
                strategies.append(
                    {
                        "id": path.stem,
                        "kind": "dsl_cross_section",
                        "format": "dsl_json",
                        "filename": path.name,
                        "code_hash": compute_code_hash(raw),
                        "name_zh": str(obj.get("name_zh") or path.stem),
                        "summary_plain_zh": str(obj.get("summary_plain_zh") or ""),
                        "category": str(obj.get("category") or "dsl_rotation"),
                        "suitable_market": str(obj.get("suitable_market") or "长桥自选主题分组 / 多标的轮动"),
                        "risk_note_zh": str(obj.get("risk_note_zh") or "组合轮动需关注调仓换手摩擦与行业集中度。"),
                        "params": [],
                        "dsl_spec": obj,
                        "source_code": raw,
                    }
                )

    if kind in ("all", "indicator", "indicators") and INDICATORS_DIR.is_dir():
        for path in sorted(INDICATORS_DIR.iterdir()):
            if path.name.startswith("_") or path.suffix != ".py":
                continue
            code = path.read_text(encoding="utf-8")
            meta = _extract_python_doc_and_meta(code, path.stem)
            params = parse_param_headers(code)
            indicators.append(
                {
                    "id": path.stem,
                    "kind": "indicator_v2",
                    "format": "python",
                    "filename": path.name,
                    "code_hash": compute_code_hash(code),
                    "name_zh": meta["name_zh"],
                    "summary_plain_zh": meta["summary_plain_zh"],
                    "category": meta["category"],
                    "suitable_market": meta["suitable_market"],
                    "risk_note_zh": meta["risk_note_zh"],
                    "applicable_markets": INDICATOR_APPLICABLE_MARKETS,
                    "supported_intervals": INDICATOR_SUPPORTED_INTERVALS,
                    "applicability_note_zh": (
                        "指标计算合同支持美股、港股、A 股、加密的日线、4 小时与 1 小时；"
                        "实际入口还会根据当前标的的原生 K 线周期禁用回退场景。"
                    ),
                    "params": [p.to_dict() for p in params],
                    "source_code": code,
                }
            )

    return {
        "strategies_count": len(strategies),
        "indicators_count": len(indicators),
        "strategies": strategies,
        "indicators": indicators,
    }


def get_library_item(kind: str, template_id: str) -> Optional[Dict[str, Any]]:
    """Lookup a single strategy or indicator template by ID."""
    clean_id = str(template_id or "").strip()
    catalog = list_library_items("all")
    bucket = catalog["indicators"] if kind in ("indicator", "indicators", "indicator_v2") else catalog["strategies"]
    for item in bucket:
        if item["id"] == clean_id:
            return dict(item)
    return None
