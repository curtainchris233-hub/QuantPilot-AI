"""V5.2 Cross-Sectional Factor Engine, Analyzer, and Trial Anti-Pollution Ledger."""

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
from engine.factors.catalog import (
    FACTOR_CATALOG,
    FACTOR_META_BY_ID,
    get_factor_catalog_payload,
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
