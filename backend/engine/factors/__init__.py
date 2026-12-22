"""V5.2 Cross-Sectional Factor Engine, Analyzer, and Trial Anti-Pollution Ledger."""

from importlib import import_module as _import_module
from typing import TYPE_CHECKING as _TYPE_CHECKING

from engine.factors.catalog import (
    FACTOR_CATALOG,
    FACTOR_META_BY_ID,
    get_factor_catalog_payload,
)

if _TYPE_CHECKING:
    from engine.factors.analyzer import (
        check_holdout_pollution,
        compute_dataset_fingerprint,
        delete_saved_factor_study,
        evaluate_factors_cross_section,
        execute_factor_study_request,
        list_research_trials,
        list_saved_factor_studies,
        record_research_trial,
    )

__all__ = [
    "FACTOR_CATALOG",
    "FACTOR_META_BY_ID",
    "get_factor_catalog_payload",
    "compute_dataset_fingerprint",
    "record_research_trial",
    "check_holdout_pollution",
    "list_research_trials",
    "evaluate_factors_cross_section",
    "execute_factor_study_request",
    "list_saved_factor_studies",
    "delete_saved_factor_study",
]


def __getattr__(name: str):
    # The analyzer itself consumes this package's catalog. Let the catalog
    # load on its own when factor_lab is imported before the legacy package.
    if name == "analyzer" or name in __all__:
        analyzer = _import_module(".analyzer", __name__)
        if name == "analyzer":
            return analyzer
        return getattr(analyzer, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__) | {"analyzer"})
