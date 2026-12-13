"""W2 / Phase 0 retirement lock: the legacy Cloudflare Edge JS quant engine is retired.

QuantPilot AI 2.0 eliminates the duplicate JS quantitative engine
(`frontend/cloudflare-quant-engine.mjs`) and edge worker
(`frontend/cloudflare-edge-worker.mjs`), achieving zero exemptions in
`scripts/indicator_singletons_baseline.json`. These assertions act as a
permanent non-regression gate preventing re-introduction of duplicate edge math.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "frontend" / "cloudflare-quant-engine.mjs"
EDGE_WORKER = ROOT / "frontend" / "cloudflare-edge-worker.mjs"
SINGLETON_BASELINE = ROOT / "scripts" / "indicator_singletons_baseline.json"


def test_legacy_edge_engine_is_retired():
    assert not ENGINE.exists(), (
        "旧 Cloudflare 边缘 JS 量化引擎已于 QuantPilot AI 2.0 Phase 0 退役，"
        "严禁重新引入 frontend/cloudflare-quant-engine.mjs。"
    )
    assert not EDGE_WORKER.exists(), (
        "旧 Cloudflare Edge Worker 已于 QuantPilot AI 2.0 Phase 0 退役，"
        "严禁重新引入 frontend/cloudflare-edge-worker.mjs。"
    )


def test_indicator_singletons_baseline_has_zero_exemptions():
    baseline = json.loads(SINGLETON_BASELINE.read_text(encoding="utf-8"))
    assert baseline == {}, (
        f"指标唯一真源基线必须保持 0 豁免项，当前残留：{baseline}"
    )
