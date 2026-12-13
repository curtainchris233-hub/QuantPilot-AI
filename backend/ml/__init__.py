from __future__ import annotations

from importlib import import_module
from typing import Any

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "FEATURE_COLS": ("ml.panel_builder", "FEATURE_COLS"),
    "build_causal_feature_panel": ("ml.panel_builder", "build_causal_feature_panel"),
    "compute_single_symbol_features": ("ml.panel_builder", "compute_single_symbol_features"),
    "DEFAULT_RADAR_UNIVERSE": ("ml.predictor_5y", "DEFAULT_RADAR_UNIVERSE"),
    "MODEL_VERSION": ("ml.predictor_5y", "MODEL_VERSION"),
    "RADAR_SNAPSHOT_KEY": ("ml.predictor_5y", "RADAR_SNAPSHOT_KEY"),
    "get_cached_radar_snapshot": ("ml.predictor_5y", "get_cached_radar_snapshot"),
    "get_symbol_prediction_and_projection": ("ml.predictor_5y", "get_symbol_prediction_and_projection"),
    "train_and_build_radar_from_bars": ("ml.predictor_5y", "train_and_build_radar_from_bars"),
    "train_and_snapshot_5y_radar": ("ml.predictor_5y", "train_and_snapshot_5y_radar"),
    "build_future_date_axis": ("ml.spacetime_15d", "build_future_date_axis"),
    "compute_15d_spacetime_projection": ("ml.spacetime_15d", "compute_15d_spacetime_projection"),
    "is_continuous_24x7_symbol": ("ml.spacetime_15d", "is_continuous_24x7_symbol"),
    "reanchor_projection_to_spot": ("ml.spacetime_15d", "reanchor_projection_to_spot"),
    "apply_triple_barrier_labeling": ("ml.triple_barrier", "apply_triple_barrier_labeling"),
}

__all__ = [
    "DEFAULT_RADAR_UNIVERSE",
    "FEATURE_COLS",
    "MODEL_VERSION",
    "RADAR_SNAPSHOT_KEY",
    "apply_triple_barrier_labeling",
    "build_causal_feature_panel",
    "build_future_date_axis",
    "compute_15d_spacetime_projection",
    "compute_single_symbol_features",
    "get_cached_radar_snapshot",
    "get_symbol_prediction_and_projection",
    "is_continuous_24x7_symbol",
    "reanchor_projection_to_spot",
    "train_and_build_radar_from_bars",
    "train_and_snapshot_5y_radar",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    value = getattr(import_module(mod_name), attr_name)
    globals()[name] = value
    return value
