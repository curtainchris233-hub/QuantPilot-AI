"""Original module names remain valid patch points after the workbench/factor split."""

from importlib import import_module
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest


@pytest.mark.parametrize(
    "facade, name, consumers",
    [
        ("intelligence.workbench_service", "get_watchlist", ("watchlist", "groups", "pulse")),
        ("intelligence.workbench_service", "SessionLocal", ("watchlist", "groups", "import_runs", "pulse")),
        ("services.v2_workbench_service", "_finite_float", ("market_analysis", "local")),
        ("services.v2_workbench_service", "_analyze_closed_bars", ("market_analysis", "brief", "discovery")),
        ("strategy_lab.factors", "compute_factor_frame", ("factor_library", "ic_suite", "cross_section")),
        ("engine.factors.analyzer", "evaluate_factors_cross_section", ("ic_analyzer", "studies")),
    ],
)
def test_legacy_patch_propagates_and_restores(facade, name, consumers):
    original = import_module(facade)
    package = "services.workbench" if "workbench" in facade else "factor_lab"
    modules = [import_module(f"{package}.{part}") for part in consumers]
    before = getattr(original, name)
    with patch.object(original, name) as replacement:
        for module in modules:
            assert getattr(module, name) is replacement
    for module in modules:
        assert getattr(module, name) is before


def test_workbench_helpers_use_original_patch_points(monkeypatch):
    from intelligence import workbench_service as personal
    from services import v2_workbench_service as local

    sessions = [{"market_code": "US"}, {"market_code": "CRYPTO"}]
    monkeypatch.setattr(personal, "get_market_sessions", lambda **kwargs: sessions)
    assert personal._split_workbench_sessions() == (sessions[:1], sessions)

    service = local.V2WorkbenchService(engine=object())
    monkeypatch.setattr(local, "get_fts5_status", lambda engine: {"engine": engine})
    assert service.get_fts5_status() == {"engine": service._get_engine()}


def test_new_factor_modules_can_load_before_legacy_imports():
    subprocess.run(
        [sys.executable, "-c", """
import sys
import factor_lab.ic_analyzer as ic
import factor_lab.studies
from engine.factors import analyzer, evaluate_factors_cross_section
from strategy_lab import factors
assert ic.evaluate_factors_cross_section is analyzer.evaluate_factors_cross_section is evaluate_factors_cross_section
assert 'factor_lab.polars_engine' not in sys.modules
from factor_lab import polars_engine, evaluate_factor_panel
assert evaluate_factor_panel is polars_engine.evaluate_factor_panel
"""],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
    )
