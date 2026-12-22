"""Regression checks for the two production-only architecture boundaries."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_architecture_boundaries", ROOT / "scripts" / "check_architecture_boundaries.py"
)
assert _spec and _spec.loader
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


def test_production_boundaries():
    count, violations = guard.check_repository(ROOT)
    assert count > 0
    assert not violations, "\n".join(violations)


@pytest.mark.parametrize(
    "statement",
    [
        "import skfolio.optimization as opt",
        "from skfolio.optimization.convex import MeanRisk",
        "from skfolio import moments as estimators",
        "from skfolio.prior import EmpiricalPrior",
        "from skfolio import RiskMeasure as Risk",
        "import skfolio as sf; sf.RiskMeasure.VARIANCE",
        "from skfolio import *",
    ],
)
def test_optimizer_imports_only_in_owner(statement):
    assert not guard.check_source(guard.OPTIMIZER, statement)
    hits = guard.check_source("backend/backtest/validator.py", "\n" + statement)
    assert len(hits) == 1
    assert hits[0].startswith("backend/backtest/validator.py:2:")
    assert guard.OPTIMIZER in hits[0]


@pytest.mark.parametrize(
    "statement",
    [
        "frame.write_parquet(path)",
        "frame.to_parquet(path)",
        "store._atomic_write_parquet(path, rows)",
        "_atomic_write_parquet(path, rows)",
        "from storage.local_market_store import _atomic_write_parquet as save; save(path, rows)",
    ],
)
def test_parquet_calls_only_in_owner(statement):
    assert not guard.check_source(guard.STORE, statement)
    hits = guard.check_source(guard.OPTIMIZER, "def export():\n    " + statement)
    assert len(hits) == 1
    assert hits[0].startswith(f"{guard.OPTIMIZER}:2:")
    assert guard.STORE in hits[0]


def test_cv_reads_and_non_code_are_allowed():
    source = """
from skfolio.model_selection import CombinatorialPurgedCV
frame = pl.read_parquet(path)
# frame.write_parquet(path)
note = "from skfolio import RiskMeasure"
"""
    for path in ("backend/backtest/validator.py", "backend/strategy_lab/rd_loop.py"):
        assert not guard.check_source(path, source)


def test_validator_exception_is_limited_to_original_statements_in_one_function():
    path = "backend/backtest/validator.py"
    source = "def compute_ledoit_wolf_allocations(symbol_bars):\n    from skfolio import RiskMeasure\n"
    assert not guard.check_source(path, source)
    assert guard.check_source("backend/other.py", source)
    assert guard.check_source(path, source.replace("compute_ledoit_wolf_allocations", "other"))
    assert guard.check_source(path, source.replace("RiskMeasure", "RiskMeasure as Risk"))
    assert guard.check_source(path, source + "    from skfolio import RiskMeasure\n")
    assert guard.check_source(path, source + "    from skfolio.optimization import MeanRisk\n")


def test_cli_reports_both_rules_and_skips_tests_and_venv(tmp_path, capsys):
    for relative in ("backend/tasks/run.py", "backend/tests/example.py", "backend/.venv/lib/third_party.py"):
        path = tmp_path / relative
        path.parent.mkdir(parents=True)
        path.write_text("import skfolio.prior\nframe.to_parquet(path)\n", encoding="utf-8")
    assert guard.main(tmp_path) == 1
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("backend/tasks/run.py:1:")
    assert lines[1].startswith("backend/tasks/run.py:2:")
