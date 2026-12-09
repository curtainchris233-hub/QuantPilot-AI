"""W2: the legacy edge engine's exported surface may only shrink (Q06 retirement ratchet).

Every exported function is a production code path that keeps the duplicate JS math alive,
so adding one must fail CI rather than quietly re-expand the engine.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SURFACE = ROOT / "scripts" / "legacy_engine_surface.json"
ENGINE = ROOT / "frontend" / "cloudflare-quant-engine.mjs"


def _exported() -> list[str]:
    source = ENGINE.read_text(encoding="utf-8")
    return sorted(re.findall(r"^export (?:async )?function ([A-Za-z0-9_]+)", source, flags=re.M))


def test_legacy_engine_does_not_grow():
    baseline = json.loads(SURFACE.read_text(encoding="utf-8"))
    frozen = set(baseline["names"])
    current = set(_exported())
    added = sorted(current - frozen)
    assert not added, "旧 JS 引擎新增了导出函数，等于扩大重复实现：" + ", ".join(added)


def test_retirement_inventory_matches_the_real_file():
    baseline = json.loads(SURFACE.read_text(encoding="utf-8"))
    assert baseline["file"] == "frontend/cloudflare-quant-engine.mjs"
    assert baseline["exported_functions"] == len(baseline["names"])
    # 文件行数只作为规模指标记录，允许减少（清退）不允许显著增加。
    assert len(ENGINE.read_text(encoding="utf-8").splitlines()) <= baseline["lines"] + 50
