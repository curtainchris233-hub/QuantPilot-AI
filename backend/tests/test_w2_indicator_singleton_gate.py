"""W2: the indicator singleton gate must actually stop new duplicate math.

The gate's value is that it fails. A test that only asserts "current repo passes" would
still pass if the scanner silently stopped matching anything.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = BACKEND_ROOT.parent / "scripts" / "check_indicator_singletons.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("check_indicator_singletons", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_real_repository_matches_the_recorded_baseline():
    module = _load_module()
    current = module.scan()
    baseline = json.loads(module.BASELINE_PATH.read_text(encoding="utf-8"))
    for path, hits in baseline.items():
        assert current.get(path, 0) <= hits, f"{path} 的重复实现变多了：{hits} → {current.get(path)}"


def test_new_duplicate_math_is_detected(tmp_path, monkeypatch):
    module = _load_module()
    fake_root = tmp_path / "repo"
    (fake_root / "frontend").mkdir(parents=True)
    (fake_root / "frontend" / "leaky.mjs").write_text(
        "function rsi(){ const avgGain = 1; const trSum = 2; return avgGain/trSum; }", encoding="utf-8"
    )
    monkeypatch.setattr(module, "REPO_ROOT", fake_root)
    counts = module.scan()
    assert counts.get("frontend/leaky.mjs", 0) >= 2


def test_gate_fails_when_a_new_file_appears(tmp_path, monkeypatch, capsys):
    module = _load_module()
    fake_root = tmp_path / "repo"
    (fake_root / "frontend").mkdir(parents=True)
    (fake_root / "frontend" / "new_engine.mjs").write_text("const avgLoss = 3;\n", encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(module, "REPO_ROOT", fake_root)
    monkeypatch.setattr(module, "BASELINE_PATH", baseline)
    assert module.main([]) == 1
    assert "新增重复实现" in capsys.readouterr().out
