"""W4/AGENTS 规则 5: score bands may only live in one table."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_score_bands.py"


def _module():
    spec = importlib.util.spec_from_file_location("check_score_bands", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_repository_does_not_exceed_the_recorded_baseline():
    mod = _module()
    current = mod.scan()
    baseline = json.loads(mod.BASELINE.read_text(encoding="utf-8"))
    for path, hits in baseline.items():
        assert current.get(path, 0) <= hits, f"{path} 的内联分界变多了"


def test_new_file_with_inline_threshold_is_detected(tmp_path, monkeypatch):
    mod = _module()
    fake = tmp_path / "frontend" / "src"
    fake.mkdir(parents=True)
    (fake / "leaky.tsx").write_text("const x = score >= 70 ? 'a' : 'b';", encoding="utf-8")
    monkeypatch.setattr(mod, "SCAN", fake)
    counts = mod.scan()
    matches = {path: hits for path, hits in counts.items() if path.endswith("leaky.tsx")}
    assert matches, f"临时目录里的内联分界没有被发现：{counts}"
    assert sum(matches.values()) == 1
