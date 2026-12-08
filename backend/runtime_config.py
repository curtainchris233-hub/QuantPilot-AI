"""Persisted runtime configuration for scoring weights and decision thresholds.

All scoring and decision modules read from `get_runtime_config()` so updates
made on `/settings` take immediate effect AND survive process restarts via the
`app_settings` database table.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import event

import database
from config import settings
from database import Base, SessionLocal, engine
from models.setting import AppSetting

logger = logging.getLogger(__name__)

CONFIG_ROW_KEY = "runtime_config"
RUNTIME_CONFIG_CACHE_TTL_SECONDS = 60.0

_table_init_lock = threading.Lock()
_table_ready_engine_id: Optional[int] = None

_cache_lock = threading.RLock()
_load_lock = threading.Lock()
_runtime_config_cache: Dict[Tuple[int, str], Tuple[float, Dict[str, Any], bool]] = {}

DEFAULT_SCORING_WEIGHTS: Dict[str, float] = {
    "investment_weight": 0.50,
    "timing_weight": 0.50,
    "risk_penalty": 0.40,
}

DEFAULT_DECISION_THRESHOLDS: Dict[str, float] = {
    "l2_min_investment": 75.0,
    "l2_min_timing": 68.0,
    "l2_max_risk": 45.0,
    "l1_max_risk_trigger": 75.0,
}

WEIGHT_KEYS = set(DEFAULT_SCORING_WEIGHTS.keys())
THRESHOLD_KEYS = set(DEFAULT_DECISION_THRESHOLDS.keys())


def _default_config() -> Dict[str, Any]:
    return {
        "default_universe": list(settings.DEFAULT_UNIVERSE),
        "benchmark": settings.DEFAULT_BENCHMARK,
        "scoring_weights": dict(DEFAULT_SCORING_WEIGHTS),
        "decision_thresholds": dict(DEFAULT_DECISION_THRESHOLDS),
        "updated_at": None,
    }


def _active_engine():
    """Resolve the active SQLAlchemy engine (respects both module rebinds and test monkeypatches)."""
    return database.engine if getattr(database, "engine", None) is not None else engine


def _active_session_factory():
    return database.SessionLocal if getattr(database, "SessionLocal", None) is not None else SessionLocal


def _cache_key(target_engine: Optional[Any] = None) -> Tuple[int, str]:
    eng = target_engine or _active_engine()
    return (id(eng), str(getattr(eng, "url", "")))


def invalidate_runtime_config_cache(target_engine: Optional[Any] = None) -> None:
    """Clear in-process runtime_config cache (call after writes or in test isolation)."""
    with _cache_lock:
        if target_engine is None:
            _runtime_config_cache.clear()
        else:
            _runtime_config_cache.pop(_cache_key(target_engine), None)


def init_runtime_config_table(target_engine: Optional[Any] = None) -> None:
    """Idempotently ensure `app_settings` exists once per engine (never per read)."""
    global _table_ready_engine_id
    eng = target_engine or _active_engine()
    if target_engine is None and _table_ready_engine_id == id(eng):
        return
    with _table_init_lock:
        if target_engine is None and _table_ready_engine_id == id(eng):
            return
        try:
            Base.metadata.create_all(bind=eng, tables=[AppSetting.__table__])
            if target_engine is None:
                _table_ready_engine_id = id(eng)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Could not ensure app_settings table: %s", exc)


def _ensure_table() -> None:
    init_runtime_config_table()


def _on_app_setting_mutated(_mapper: Any, _connection: Any, target: Any) -> None:
    if getattr(target, "key", None) == CONFIG_ROW_KEY:
        invalidate_runtime_config_cache()


event.listen(AppSetting, "after_insert", _on_app_setting_mutated)
event.listen(AppSetting, "after_update", _on_app_setting_mutated)
event.listen(AppSetting, "after_delete", _on_app_setting_mutated)


def _merge_stored(raw: Dict[str, Any]) -> Dict[str, Any]:
    cfg = _default_config()
    if isinstance(raw.get("default_universe"), list) and raw["default_universe"]:
        cfg["default_universe"] = [
            str(sym).strip().upper()
            for sym in raw["default_universe"]
            if str(sym).strip()
        ]
    if isinstance(raw.get("benchmark"), str) and raw["benchmark"].strip():
        cfg["benchmark"] = raw["benchmark"].strip().upper()

    raw_weights = raw.get("scoring_weights")
    if isinstance(raw_weights, dict):
        for k in WEIGHT_KEYS:
            if k in raw_weights:
                try:
                    val = float(raw_weights[k])
                    if math.isfinite(val):
                        cfg["scoring_weights"][k] = val
                except (TypeError, ValueError):
                    pass

    raw_thresholds = raw.get("decision_thresholds")
    if isinstance(raw_thresholds, dict):
        for k in THRESHOLD_KEYS:
            if k in raw_thresholds:
                try:
                    val = float(raw_thresholds[k])
                    if math.isfinite(val):
                        cfg["decision_thresholds"][k] = val
                except (TypeError, ValueError):
                    pass

    if raw.get("updated_at") is None or isinstance(raw.get("updated_at"), str):
        cfg["updated_at"] = raw.get("updated_at")
    return cfg


def load_runtime_config(*, force_refresh: bool = False) -> Tuple[Dict[str, Any], bool]:
    """Return `(config_dict, persisted)` from the database with a 60s per-engine cache.

    Uses a single-flight lock so concurrent cold callers never stampede the database
    with duplicate connection handshakes. Falls back to defaults with `persisted=False`
    only if the database is unreachable.
    """
    key = _cache_key()
    now_mono = time.monotonic()
    if not force_refresh:
        with _cache_lock:
            hit = _runtime_config_cache.get(key)
            if hit is not None and hit[0] > now_mono:
                return copy.deepcopy(hit[1]), hit[2]

    with _load_lock:
        if not force_refresh:
            now_mono = time.monotonic()
            with _cache_lock:
                hit = _runtime_config_cache.get(key)
                if hit is not None and hit[0] > now_mono:
                    return copy.deepcopy(hit[1]), hit[2]

        _ensure_table()
        db = _active_session_factory()()
        try:
            row = db.query(AppSetting).filter_by(key=CONFIG_ROW_KEY).first()
            if row and row.value_json:
                stored = json.loads(row.value_json)
                if isinstance(stored, dict):
                    merged = _merge_stored(stored)
                    with _cache_lock:
                        _runtime_config_cache[key] = (
                            time.monotonic() + RUNTIME_CONFIG_CACHE_TTL_SECONDS,
                            copy.deepcopy(merged),
                            True,
                        )
                    return merged, True
            cfg = _default_config()
            with _cache_lock:
                _runtime_config_cache[key] = (
                    time.monotonic() + RUNTIME_CONFIG_CACHE_TTL_SECONDS,
                    copy.deepcopy(cfg),
                    True,
                )
            return cfg, True
        except Exception as exc:
            logger.warning("Failed to load persisted runtime_config: %s", exc)
            return _default_config(), False
        finally:
            db.close()


def get_cached_runtime_config() -> Optional[Dict[str, Any]]:
    """Non-blocking cache-only read of runtime_config (returns None on cold miss without DB I/O)."""
    key = _cache_key()
    now_mono = time.monotonic()
    with _cache_lock:
        hit = _runtime_config_cache.get(key)
        if hit is not None and hit[0] > now_mono:
            return copy.deepcopy(hit[1])
    return None


def get_runtime_config() -> Dict[str, Any]:
    cfg, _ = load_runtime_config()
    return cfg


class ConfigValidationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def update_runtime_config(
    payload: Dict[str, Any],
) -> Tuple[str, Dict[str, Any], Dict[str, List[str]], bool]:
    """Validate, merge, and persist configuration overrides.

    Returns `(status, config, rejected_keys, persisted)`.
    Raises `ConfigValidationError` on invalid numeric values or out-of-range inputs.
    """
    current, _ = load_runtime_config()
    candidate = copy.deepcopy(current)

    unknown: Dict[str, List[str]] = {}
    valid_updates = 0

    if "scoring_weights" in payload:
        incoming = payload.get("scoring_weights")
        if incoming is not None and not isinstance(incoming, dict):
            raise ConfigValidationError("INVALID_VALUE", "scoring_weights 必须为对象。")
        incoming = incoming or {}
        bad = [k for k in incoming if k not in WEIGHT_KEYS]
        if bad:
            unknown["scoring_weights"] = bad
        for k, v in incoming.items():
            if k not in WEIGHT_KEYS:
                continue
            try:
                num = float(v)
            except (TypeError, ValueError):
                raise ConfigValidationError("INVALID_VALUE", f"{k} 必须为数字。")
            if not math.isfinite(num):
                raise ConfigValidationError("INVALID_VALUE", f"{k} 必须为有限数字。")
            if k in ("investment_weight", "timing_weight") and num < 0:
                raise ConfigValidationError("OUT_OF_RANGE", f"{k} 不能小于 0。")
            if k == "risk_penalty" and not (0.0 <= num <= 1.0):
                raise ConfigValidationError("OUT_OF_RANGE", "risk_penalty 必须在 0 到 1 之间。")
            candidate["scoring_weights"][k] = num
            valid_updates += 1

        if (
            candidate["scoring_weights"]["investment_weight"]
            + candidate["scoring_weights"]["timing_weight"]
            <= 0
        ):
            raise ConfigValidationError(
                "INVALID_WEIGHT_SUM",
                "investment_weight 与 timing_weight 之和必须大于 0。",
            )

    if "decision_thresholds" in payload:
        incoming = payload.get("decision_thresholds")
        if incoming is not None and not isinstance(incoming, dict):
            raise ConfigValidationError("INVALID_VALUE", "decision_thresholds 必须为对象。")
        incoming = incoming or {}
        bad = [k for k in incoming if k not in THRESHOLD_KEYS]
        if bad:
            unknown["decision_thresholds"] = bad
        for k, v in incoming.items():
            if k not in THRESHOLD_KEYS:
                continue
            try:
                num = float(v)
            except (TypeError, ValueError):
                raise ConfigValidationError("INVALID_VALUE", f"{k} 必须为数字。")
            if not math.isfinite(num):
                raise ConfigValidationError("INVALID_VALUE", f"{k} 必须为有限数字。")
            if not (0.0 <= num <= 100.0):
                raise ConfigValidationError("OUT_OF_RANGE", f"{k} 必须在 0 到 100 之间。")
            candidate["decision_thresholds"][k] = num
            valid_updates += 1

    extra_top_keys = [
        k for k in payload.keys() if k not in ("scoring_weights", "decision_thresholds")
    ]
    if extra_top_keys:
        unknown["top_level"] = extra_top_keys

    if valid_updates == 0:
        return "NO_CHANGE", current, unknown, True

    candidate["updated_at"] = datetime.now(timezone.utc).isoformat()
    _ensure_table()
    db = _active_session_factory()()
    try:
        row = db.query(AppSetting).filter_by(key=CONFIG_ROW_KEY).first()
        serialized = json.dumps(candidate, ensure_ascii=False)
        if row is None:
            row = AppSetting(key=CONFIG_ROW_KEY, value_json=serialized)
            db.add(row)
        else:
            row.value_json = serialized
        db.commit()
        invalidate_runtime_config_cache()
        return "UPDATED", candidate, unknown, True
    except Exception as exc:
        db.rollback()
        logger.error("Failed to persist runtime_config: %s", exc)
        raise
    finally:
        db.close()


def reset_runtime_config() -> None:
    """Delete persisted runtime config row (primarily for test isolation)."""
    _ensure_table()
    invalidate_runtime_config_cache()
    db = _active_session_factory()()
    try:
        db.query(AppSetting).filter_by(key=CONFIG_ROW_KEY).delete()
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()
        invalidate_runtime_config_cache()
