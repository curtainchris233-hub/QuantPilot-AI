"""Immutable Strategy Registry, Append-Only Experiment Ledger, Drift Monitor & Leaderboard Triage (`v4.1.0`)."""

from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import logging
import os
import sys
import threading
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

from sqlalchemy.orm import object_session

import database
from config import settings
from backtest.strategies import BaseStrategy, get_available_strategies
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_bot_tables, ensure_monitor_tables, ensure_shadow_tables, ensure_strategy_tables
from models.bot import TradingBot
from models.shadow import ShadowSession, ShadowTrade
from models.strategy_registry import (
    StrategyApproval,
    StrategyDriftEvent,
    StrategyExperiment,
    StrategyValidationReport,
    StrategyVersion,
)
from services.market_calendar import MARKET_TZ, _session_bounds_utc
from strategy_lab.indicators import normalize_market_code

logger = logging.getLogger(__name__)

# Frozen institutional admission thresholds (locked on StrategyVersion before Holdout runs)
DEFAULT_FROZEN_THRESHOLDS: Dict[str, Any] = {
    "min_oos_trades_1d": 20,
    "min_oos_trades_4h": 25,
    "min_oos_trades_60m": 30,
    "min_oos_sharpe": 0.60,
    "min_dsr_pct": 90.0,
    "max_pbo": 0.35,
    "min_stress_2x_return_pct": 0.0,
    "max_lookahead_flips": 0,
    "min_shadow_days": 14,
    "min_shadow_trades": 10,
    "max_return_drift_pct": 12.0,
    "max_dd_excess_pct": 5.0,
}

CODE_HASH_MANIFEST_SCHEMA = "quantpilot.strategy_code_manifest.v1"
CODE_HASH_MANIFEST_FILENAME = "strategy_code_manifest.json"

VALIDATION_DEPENDENCY_FILES: tuple[str, ...] = (
    "quant_core/indicators.py",
    "strategy_lab/indicators.py",
    "data_gateway/closed_bars.py",
    "data_gateway/bar_validation.py",
    "services/market_calendar.py",
    "backtest/strategies.py",
    "backtest/engine.py",
    "backtest/execution_model.py",
    "backtest/metrics.py",
    "backtest/robustness.py",
    "backtest/validator.py",
    "strategy_lab/verifier.py",
)

FORMAL_SIGNAL_STATES = frozenset({"VALIDATED", "SHADOW_RUNNING", "SHADOW_PASSED", "APPROVED_LIVE"})

_registered_versions_lock = threading.Lock()
_registered_versions_ready_engine_id: Optional[int] = None


def _utc_naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _is_sha256_hex(val: Any) -> bool:
    if not isinstance(val, str) or len(val) != 64:
        return False
    return all(ch in "0123456789abcdef" for ch in val.lower())


def normalize_strategy_timeframe(timeframe: Optional[str]) -> str:
    """Canonicalize timeframe aliases while preserving monthly ('1M') vs 1-minute ('1m')."""
    raw = str(timeframe or "1d").strip()
    if not raw:
        return "1d"
    # Check monthly forms BEFORE lowercasing so '1M' never collides with 1-minute '1m'.
    if raw == "1M" or raw.lower() == "1mo":
        return "1mo"
    lower = raw.lower()
    if lower in ("1h", "60m"):
        return "60m"
    if lower in ("4h", "240m"):
        return "4h"
    if lower in ("1w", "1wk"):
        return "1wk"
    if lower == "1d":
        return "1d"
    if lower == "1m":
        return "1m"
    return lower


def _backend_source_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _resolve_manifest_app_version(backend_root: Path) -> str:
    for candidate in (backend_root.parent / "VERSION", backend_root / "VERSION"):
        try:
            if candidate.is_file():
                val = candidate.read_text(encoding="utf-8").strip()
                if val:
                    return val
        except OSError:
            continue
    return str(getattr(settings, "APP_VERSION", "") or "").strip()


def _validation_dependencies_from_source(backend_root: Optional[Path] = None) -> str:
    """Compute SHA-256 over all tracked validation dependency source files."""
    root = backend_root if backend_root is not None else _backend_source_root()
    digest = hashlib.sha256()
    for rel_path in VALIDATION_DEPENDENCY_FILES:
        file_path = root / rel_path
        if not file_path.is_file():
            raise FileNotFoundError(f"Missing validation dependency source file: {file_path}")
        digest.update(file_path.read_text(encoding="utf-8").encode("utf-8"))
    return digest.hexdigest()


def _manifest_candidate_paths() -> List[Path]:
    candidates: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / CODE_HASH_MANIFEST_FILENAME)
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / CODE_HASH_MANIFEST_FILENAME)
    candidates.append(Path(__file__).resolve().parent / CODE_HASH_MANIFEST_FILENAME)
    candidates.append(_backend_source_root() / CODE_HASH_MANIFEST_FILENAME)
    deduped: List[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path)
        if key not in seen:
            seen.add(key)
            deduped.append(path)
    return deduped


def build_code_hash_manifest(backend_root: Optional[Path] = None) -> Dict[str, Any]:
    """Build a tamper-evident build-time manifest of strategy code hashes for frozen runtimes."""
    root = backend_root if backend_root is not None else _backend_source_root()
    deps_sha256 = _validation_dependencies_from_source(root)
    dependency_files = [
        {
            "path": rel_path,
            "sha256": hashlib.sha256(
                (root / rel_path).read_text(encoding="utf-8").encode("utf-8")
            ).hexdigest(),
        }
        for rel_path in VALIDATION_DEPENDENCY_FILES
    ]

    strategies: Dict[str, Dict[str, str]] = {}
    catalog = get_available_strategies()
    for strategy_id in sorted(catalog.keys()):
        meta = catalog[strategy_id]
        strat_cls = meta["class"]
        class_key = f"{strat_cls.__module__}.{strat_cls.__qualname__}"
        src = inspect.getsource(strat_cls)
        source_sha256 = hashlib.sha256(src.encode("utf-8")).hexdigest()
        code_hash = hashlib.sha256((deps_sha256 + src).encode("utf-8")).hexdigest()
        strategies[class_key] = {
            "strategy_id": strategy_id,
            "code_hash": code_hash,
            "source_sha256": source_sha256,
        }

    payload: Dict[str, Any] = {
        "schema": CODE_HASH_MANIFEST_SCHEMA,
        "app_version": _resolve_manifest_app_version(root),
        "validation_dependencies_sha256": deps_sha256,
        "dependency_files": dependency_files,
        "strategies": dict(sorted(strategies.items())),
    }
    manifest_sha256 = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    return {
        **payload,
        "manifest_sha256": manifest_sha256,
    }


def write_code_hash_manifest(path: Path, backend_root: Optional[Path] = None) -> Dict[str, Any]:
    """Generate and atomically write the verified strategy code-hash manifest JSON."""
    manifest = build_code_hash_manifest(backend_root=backend_root)
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.tmp.{os.getpid()}"
    tmp_path.write_text(json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, target)
    return manifest


def load_verified_code_hash_manifest(manifest_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Load and cryptographically verify `strategy_code_manifest.json` (fails closed on tampering)."""
    target: Optional[Path] = None
    if manifest_path is not None:
        candidate = Path(manifest_path)
        if candidate.is_file():
            target = candidate
    else:
        for candidate in _manifest_candidate_paths():
            if candidate.is_file():
                target = candidate
                break

    if target is None:
        return None

    try:
        raw_text = target.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except Exception as exc:
        raise RuntimeError(f"Failed to parse strategy code-hash manifest at {target}: {exc}") from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"Invalid strategy code-hash manifest format at {target}: expected JSON object.")

    if data.get("schema") != CODE_HASH_MANIFEST_SCHEMA:
        raise RuntimeError(
            f"Unsupported strategy code-hash manifest schema at {target}: {data.get('schema')!r}."
        )

    claimed_sha = data.get("manifest_sha256")
    if not _is_sha256_hex(claimed_sha):
        raise RuntimeError(f"Tampered or incomplete strategy code-hash manifest at {target}: invalid manifest_sha256.")

    payload = {k: v for k, v in data.items() if k != "manifest_sha256"}
    expected_sha = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    if not hmac.compare_digest(str(claimed_sha).lower(), expected_sha):
        raise RuntimeError(
            f"Tampered strategy code-hash manifest at {target}: manifest_sha256 mismatch."
        )

    deps_sha = data.get("validation_dependencies_sha256")
    if not _is_sha256_hex(deps_sha):
        raise RuntimeError(f"Invalid validation_dependencies_sha256 in manifest at {target}.")

    dep_files = data.get("dependency_files")
    if not isinstance(dep_files, list) or [
        item.get("path") if isinstance(item, dict) else None for item in dep_files
    ] != list(VALIDATION_DEPENDENCY_FILES):
        raise RuntimeError(f"Incomplete or mismatched dependency_files list in manifest at {target}.")
    for item in dep_files:
        if not isinstance(item, dict) or not _is_sha256_hex(item.get("sha256")):
            raise RuntimeError(f"Invalid dependency file entry in manifest at {target}.")

    strategies = data.get("strategies")
    if not isinstance(strategies, dict) or not strategies:
        raise RuntimeError(f"Missing strategies map in manifest at {target}.")
    for cls_key, entry in strategies.items():
        if (
            not isinstance(cls_key, str)
            or not isinstance(entry, dict)
            or not _is_sha256_hex(entry.get("code_hash"))
            or not _is_sha256_hex(entry.get("source_sha256"))
        ):
            raise RuntimeError(f"Invalid strategy entry {cls_key!r} in manifest at {target}.")

    return data


def clear_code_hash_caches() -> None:
    """Clear LRU caches for strategy code-hash resolution (used by tests & reload hooks)."""
    _validation_dependencies.cache_clear()
    compute_strategy_code_hash.cache_clear()


@lru_cache(maxsize=1)
def _validation_dependencies() -> str:
    """A strategy also changes when shared indicators, calendar, bar validation, fills or rules change."""
    root = _backend_source_root()
    if all((root / rel_path).is_file() for rel_path in VALIDATION_DEPENDENCY_FILES):
        return _validation_dependencies_from_source(root)

    manifest = load_verified_code_hash_manifest()
    if manifest is None:
        raise RuntimeError(
            "Unable to compute validation dependencies hash: backend source files are unavailable "
            f"and no verified {CODE_HASH_MANIFEST_FILENAME} was found."
        )
    return str(manifest["validation_dependencies_sha256"])


@lru_cache(maxsize=None)
def compute_strategy_code_hash(strat_cls: type[BaseStrategy]) -> str:
    deps_hash = _validation_dependencies()
    try:
        src = inspect.getsource(strat_cls)
    except (OSError, TypeError) as exc:
        class_key = f"{strat_cls.__module__}.{strat_cls.__qualname__}"
        manifest = load_verified_code_hash_manifest()
        if manifest is None:
            raise RuntimeError(
                f"Unable to inspect source for strategy {class_key!r} and no verified "
                f"{CODE_HASH_MANIFEST_FILENAME} is available."
            ) from exc
        manifest_deps = str(manifest.get("validation_dependencies_sha256") or "")
        if not hmac.compare_digest(manifest_deps.lower(), deps_hash.lower()):
            raise RuntimeError(
                f"Strategy code-hash manifest dependency digest mismatch for {class_key!r}: "
                "manifest does not match active validation dependencies."
            ) from exc
        entry = (manifest.get("strategies") or {}).get(class_key)
        if not isinstance(entry, dict) or not _is_sha256_hex(entry.get("code_hash")):
            raise RuntimeError(
                f"Unknown or unverified strategy class {class_key!r} in frozen runtime: "
                f"not present in verified {CODE_HASH_MANIFEST_FILENAME}."
            ) from exc
        return str(entry["code_hash"])
    return hashlib.sha256((deps_hash + src).encode("utf-8")).hexdigest()


def compute_params_hash(params: Optional[Dict[str, Any]], timeframe: str = "1d") -> str:
    payload = {"timeframe": normalize_strategy_timeframe(timeframe), "params": params or {}}
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


STALE_REASON = "这份历史报告与当前规则或参数不匹配，或缺少验证依据。请按当前规则重新验证。"


def validation_inputs(report: StrategyValidationReport) -> Dict[str, Any]:
    stages = _parse_json(report.stages_json, [])
    if not isinstance(stages, list) or not stages or not isinstance(stages[0], dict):
        return {}
    metrics = stages[0].get("metrics")
    inputs = metrics.get("validation_inputs") if isinstance(metrics, dict) else None
    return inputs if isinstance(inputs, dict) else {}


def current_validation(ver: StrategyVersion, report: Optional[StrategyValidationReport] = None):
    """Only the version's own latest, reproducible run may supply current metrics."""
    if ver is None or not ver.latest_validation_id:
        return None
    if report is None:
        db = object_session(ver)
        report = db.get(StrategyValidationReport, ver.latest_validation_id) if db is not None else None
    if not report or report.id != ver.latest_validation_id or report.strategy_version_id != ver.id:
        return None
    inputs = validation_inputs(report)
    meta = get_available_strategies().get(ver.strategy_id)
    params = _parse_json(ver.params_json, None)
    thresholds = _parse_json(ver.frozen_thresholds_json, None)
    if not meta or not isinstance(params, dict) or not thresholds or not ver.thresholds_frozen:
        return None
    if not (
        report.strategy_id == ver.strategy_id and report.symbol == ver.target_symbol
        and normalize_strategy_timeframe(report.timeframe) == normalize_strategy_timeframe(ver.timeframe)
        and report.market == ver.target_market
        and _parse_json(report.frozen_thresholds_json, None) == thresholds
        and inputs.get("code_hash") == ver.code_hash == compute_strategy_code_hash(meta["class"])
        and inputs.get("params_hash") == ver.params_hash == compute_params_hash(params, ver.timeframe)
        and inputs.get("symbol") == report.symbol
        and _is_sha256_hex(inputs.get("bars_sha256"))
        and isinstance(inputs.get("execution"), dict)
        and {"stop_loss_pct", "take_profit_pct", "cooldown_bars", "initial_capital",
             "commission_per_trade", "slippage_pct"} <= inputs["execution"].keys()
    ):
        return None
    return report


def validated_version(ver: StrategyVersion, report: Optional[StrategyValidationReport] = None) -> bool:
    return ver.lifecycle_state in FORMAL_SIGNAL_STATES and _passed_history(current_validation(ver, report))


def _passed_history(current: Optional[StrategyValidationReport]) -> bool:
    if not current or not current.core_10_passed or current.overall_status not in FORMAL_SIGNAL_STATES:
        return False
    stages = _parse_json(current.stages_json, [])
    return isinstance(stages, list) and len(stages) == 12 and all(
        isinstance(st, dict) and st.get("stage_num") == idx and st.get("status") == "PASS"
        for idx, st in enumerate(stages[:10], 1)
    )


def serialize_strategy_version(row: StrategyVersion, report: Optional[StrategyValidationReport] = None) -> Dict[str, Any]:
    current = current_validation(row, report)
    valid = row.lifecycle_state in FORMAL_SIGNAL_STATES and _passed_history(current)
    stale = bool(row.latest_validation_id and not current) or (row.lifecycle_state in FORMAL_SIGNAL_STATES and not valid)
    state = "RESEARCH" if stale and row.lifecycle_state in FORMAL_SIGNAL_STATES else row.lifecycle_state
    return {
        "id": row.id,
        "strategy_id": row.strategy_id,
        "strategy_name": row.strategy_name,
        "version": row.version,
        "version_tag": row.version_tag,
        "code_hash": row.code_hash,
        "params_hash": row.params_hash,
        "params": _parse_json(row.params_json, {}),
        "family": row.family,
        "economic_rationale": row.economic_rationale,
        "applicable_markets": _parse_json(row.applicable_markets_json, []),
        "timeframe": row.timeframe,
        "param_bounds": _parse_json(row.param_bounds_json, {}),
        "risk_budget_pct": float(row.risk_budget_pct or 1.0),
        "execution_conditions": row.execution_conditions,
        "invalidation_conditions": row.invalidation_conditions,
        "frozen_thresholds": _parse_json(row.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS),
        "thresholds_frozen": bool(row.thresholds_frozen),
        "lifecycle_state": state,
        "validation_stale": stale,
        "can_emit_formal_signal": valid,
        "can_trade_live": state == "APPROVED_LIVE" and valid,
        "target_symbol": row.target_symbol,
        "target_market": row.target_market,
        "expected_metrics": _parse_json(row.expected_metrics_json, None) if valid else None,
        "latest_validation_id": row.latest_validation_id,
        "linked_shadow_session_id": row.linked_shadow_session_id,
        "holdout_eval_count": int(row.holdout_eval_count or 0),
        "approved_by": row.approved_by,
        "approved_at": _iso_utc(row.approved_at),
        "approval_note": row.approval_note,
        "retired_reason": row.retired_reason,
        "created_at": _iso_utc(row.created_at),
        "updated_at": _iso_utc(row.updated_at),
    }


def serialize_experiment(row: StrategyExperiment) -> Dict[str, Any]:
    summary = _parse_json(row.summary_json, None)
    stale = False
    if row.experiment_type == "FULL_12_STAGE" and row.status == "PASS":
        db = object_session(row)
        ver = db.get(StrategyVersion, row.strategy_version_id) if db and row.strategy_version_id else None
        report = current_validation(ver) if ver else None
        stale = not report or not _passed_history(report) or not isinstance(summary, dict) or (
            summary.get("validation_inputs") != validation_inputs(report)
        )
    result = {
        "id": row.id,
        "experiment_uid": row.experiment_uid,
        "strategy_id": row.strategy_id,
        "strategy_version_id": row.strategy_version_id,
        "experiment_type": row.experiment_type,
        "symbol": row.symbol,
        "market": row.market,
        "timeframe": row.timeframe,
        "params": _parse_json(row.params_json, {}),
        "trial_count_added": int(row.trial_count_added or 1),
        "cumulative_trials": int(row.cumulative_trials or 1),
        "net_return_pct": row.net_return_pct,
        "oos_return_pct": row.oos_return_pct,
        "sharpe_ratio": row.sharpe_ratio,
        "oos_sharpe_ratio": row.oos_sharpe_ratio,
        "dsr_pct": row.dsr_pct,
        "pbo": row.pbo,
        "max_drawdown_pct": row.max_drawdown_pct,
        "trade_count": int(row.trade_count or 0),
        "status": row.status,
        "failure_reasons": _parse_json(row.failure_reasons_json, []),
        "summary": summary,
        "created_at": _iso_utc(row.created_at),
    }
    if stale:
        result.update(status="STALE", failure_reasons=[STALE_REASON], summary=None, net_return_pct=None,
                      oos_return_pct=None, sharpe_ratio=None, oos_sharpe_ratio=None, dsr_pct=None,
                      pbo=None, max_drawdown_pct=None)
    return result


def build_6_stage_promotion_summary(stages: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Map the 12 granular audit checks into 6 zero-duplication user-facing promotion gates (P1-04)."""
    by_idx = {int(st.get("stage_num") or 0): st for st in (stages or []) if isinstance(st, dict)}
    groups = [
        (1, "DATA_AND_NO_LOOKAHEAD", "数据质量与防未来函数", (1, 2)),
        (2, "REALISTIC_OOS_EDGE", "真实规则回测与独立样本外", (3, 4)),
        (3, "WFO_PARAM_REGIME", "滚动窗口·参数高原·牛熊适应", (5, 6, 7)),
        (4, "STRESS_AND_DE_OVERFIT", "双倍摩擦压力·重采样·DSR/PBO", (8, 9, 10)),
        (5, "FORWARD_SHADOW_PROOF", "实时影子盘前向验证", (11,)),
        (6, "HUMAN_LIVE_APPROVAL", "人工复核与分策略实盘授权", (12,)),
    ]
    out: List[Dict[str, Any]] = []
    for g_idx, code, name_zh, sub_nums in groups:
        subs = [by_idx[n] for n in sub_nums if n in by_idx]
        statuses = [str(s.get("status") or "PENDING").upper() for s in subs]
        if len(statuses) == len(sub_nums) and all(st == "PASS" for st in statuses):
            g_status = "PASS"
        elif "FAIL" in statuses:
            g_status = "FAIL"
        else:
            g_status = "PENDING"
        out.append(
            {
                "gate_index": g_idx,
                "code": code,
                "name_zh": name_zh,
                "status": g_status,
                "passed_sub_count": sum(1 for st in statuses if st == "PASS"),
                "total_sub_count": len(sub_nums),
                "sub_stage_indices": list(sub_nums),
            }
        )
    return out


def serialize_validation_report(row: StrategyValidationReport) -> Dict[str, Any]:
    db = object_session(row)
    ver = db.get(StrategyVersion, row.strategy_version_id) if db is not None else None
    current = current_validation(ver, row) is not None and (not row.core_10_passed or _passed_history(row))
    stages = _parse_json(row.stages_json, []) if current else []
    rec = str(row.recommendation or "CONTINUE_RESEARCH").upper()
    if rec in ("APPROVED_LIVE", "READY_FOR_HUMAN_APPROVAL", "PROMOTE_TO_SHADOW"):
        verdict_code = "READY_FOR_NEXT_STAGE_SIM"
    elif rec == "RETIRE" or row.overall_status == "HOLDOUT_CONTAMINATED":
        verdict_code = "ELIMINATED_OR_BELOW_THRESHOLD"
    else:
        verdict_code = "CONTINUE_RESEARCH"
    result = {
        "id": row.id,
        "strategy_version_id": row.strategy_version_id,
        "strategy_id": row.strategy_id,
        "symbol": row.symbol,
        "market": row.market,
        "timeframe": row.timeframe,
        "frozen_thresholds": _parse_json(row.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS),
        "stages": stages,
        "six_stage_summary": build_6_stage_promotion_summary(stages),
        "research_verdict_code": verdict_code,
        "overall_status": row.overall_status,
        "passed_stages_count": int(row.passed_stages_count or 0),
        "core_10_passed": bool(row.core_10_passed),
        "cumulative_trials_used": int(row.cumulative_trials_used or 1),
        "net_return_pct": row.net_return_pct,
        "oos_return_pct": row.oos_return_pct,
        "oos_sharpe": row.oos_sharpe,
        "dsr_pct": row.dsr_pct,
        "pbo": row.pbo,
        "stress_2x_return_pct": row.stress_2x_return_pct,
        "regime_summary": _parse_json(row.regime_summary_json, None),
        "bootstrap_summary": _parse_json(row.bootstrap_summary_json, None),
        "recommendation": row.recommendation,
        "recommendation_zh": row.recommendation_zh,
        "created_at": _iso_utc(row.created_at),
    }


    if not current:
        result.update(
            overall_status="STALE", core_10_passed=False, passed_stages_count=0,
            recommendation="CONTINUE_RESEARCH", recommendation_zh=STALE_REASON,
            research_verdict_code="CONTINUE_RESEARCH", six_stage_summary=[],
            net_return_pct=None, oos_return_pct=None, oos_sharpe=None, dsr_pct=None, pbo=None,
            stress_2x_return_pct=None, regime_summary=None, bootstrap_summary=None,
        )
    return result


def serialize_drift_event(row: StrategyDriftEvent) -> Dict[str, Any]:
    return {
        "id": row.id,
        "strategy_id": row.strategy_id,
        "strategy_version_id": row.strategy_version_id,
        "source_type": row.source_type,
        "symbol": row.symbol,
        "expected_return_pct": row.expected_return_pct,
        "actual_return_pct": row.actual_return_pct,
        "return_drift_pct": row.return_drift_pct,
        "expected_max_dd_pct": row.expected_max_dd_pct,
        "actual_max_dd_pct": row.actual_max_dd_pct,
        "severity": row.severity,
        "action_taken": row.action_taken,
        "detail_zh": row.detail_zh,
        "created_at": _iso_utc(row.created_at),
    }


def get_or_create_strategy_version(
    strategy_id: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    timeframe: str = "1d",
    target_symbol: Optional[str] = None,
    custom_thresholds: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return existing immutable StrategyVersion for `(strategy_id, code_hash, params_hash, timeframe)`
    or create a new version snapshot with frozen admission thresholds."""
    ensure_strategy_tables()
    catalog = get_available_strategies()
    if strategy_id not in catalog:
        raise ValueError(f"未注册的策略 ID：{strategy_id}")

    meta = catalog[strategy_id]
    strat_cls = meta["class"]
    merged_params = {**(meta.get("default_params") or {}), **(params or {})}
    tf = normalize_strategy_timeframe(timeframe)
    code_h = compute_strategy_code_hash(strat_cls)
    params_h = compute_params_hash(merged_params, timeframe=tf)

    canon_sym: Optional[str] = None
    target_mkt: Optional[str] = None
    if target_symbol:
        try:
            ident = resolve_symbol_identity(target_symbol)
            canon_sym = ident["canonical"]
            target_mkt = normalize_market_code(canon_sym, ident.get("market"))
        except Exception:
            canon_sym = str(target_symbol).strip().upper() or None
            target_mkt = normalize_market_code(canon_sym or "")

    db = SessionLocal()
    try:
        candidates = db.query(StrategyVersion).filter_by(
            strategy_id=strategy_id, code_hash=code_h, params_hash=params_h, timeframe=tf
        )
        if canon_sym:
            candidates = candidates.filter(
                (StrategyVersion.target_symbol == canon_sym) | StrategyVersion.target_symbol.is_(None)
            )
        existing = candidates.order_by(StrategyVersion.id.desc()).first()
        if existing is not None:
            # Never mutate frozen_thresholds once created/evaluated!
            if canon_sym and not existing.target_symbol:
                existing.target_symbol = canon_sym
                existing.target_market = target_mkt
                db.commit()
                db.refresh(existing)
            return serialize_strategy_version(existing)

        max_ver_row = (
            db.query(StrategyVersion)
            .filter_by(strategy_id=strategy_id)
            .order_by(StrategyVersion.version.desc())
            .first()
        )
        next_ver = int(max_ver_row.version + 1) if max_ver_row is not None else 1
        ver_tag = f"{strategy_id}@v{next_ver}-{code_h[:6]}{params_h[:6]}"

        frozen = dict(DEFAULT_FROZEN_THRESHOLDS)
        if isinstance(custom_thresholds, dict):
            # Only allow tightening thresholds (stricter, never looser than institutional floor!)
            for k, v in custom_thresholds.items():
                if k in frozen and isinstance(v, (int, float)):
                    if k.startswith("min_"):
                        frozen[k] = max(float(frozen[k]), float(v))
                    elif k.startswith("max_"):
                        frozen[k] = min(float(frozen[k]), float(v))

        row = StrategyVersion(
            strategy_id=strategy_id,
            strategy_name=meta["name"],
            version=next_ver,
            version_tag=ver_tag,
            code_hash=code_h,
            params_hash=params_h,
            params_json=_canonical_json(merged_params),
            family=str(meta.get("family") or "quantitative"),
            economic_rationale=str(meta.get("economic_rationale") or meta.get("description") or ""),
            applicable_markets_json=json.dumps(meta.get("applicable_markets") or ["CN", "US", "CRYPTO", "HK"]),
            timeframe=tf,
            param_bounds_json=_canonical_json(meta.get("param_bounds") or {}),
            risk_budget_pct=float(meta.get("risk_budget_pct") or 1.0),
            execution_conditions=str(meta.get("execution_conditions") or "闭合 K 线确认后于下一根 K 线开盘成交"),
            invalidation_conditions=str(meta.get("invalidation_conditions") or "跌破止损位或滚动样本外漂移超限自动停机"),
            frozen_thresholds_json=_canonical_json(frozen),
            thresholds_frozen=True,
            lifecycle_state="RESEARCH",
            target_symbol=canon_sym,
            target_market=target_mkt,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return serialize_strategy_version(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ensure_registered_strategy_versions(*, skip_if_ready: bool = False) -> List[Dict[str, Any]]:
    """Seed baseline `v1` StrategyVersion rows for every registered strategy idempotently in 1 query."""
    global _registered_versions_ready_engine_id
    eng_id = id(database.engine)
    if skip_if_ready and _registered_versions_ready_engine_id == eng_id:
        return []

    ensure_strategy_tables()
    catalog = get_available_strategies()
    with _registered_versions_lock:
        if skip_if_ready and _registered_versions_ready_engine_id == id(database.engine):
            return []

        expected_keys: Dict[str, tuple[str, str]] = {}
        for sid, meta in catalog.items():
            default_params = dict(meta.get("default_params") or {})
            expected_keys[sid] = (
                compute_strategy_code_hash(meta["class"]),
                compute_params_hash(default_params, timeframe="1d"),
            )

        existing_by_key: Dict[tuple[str, str, str], StrategyVersion] = {}
        db = SessionLocal()
        try:
            rows = (
                db.query(StrategyVersion)
                .filter(
                    StrategyVersion.timeframe == "1d",
                    StrategyVersion.strategy_id.in_(list(catalog.keys())),
                )
                .all()
            )
            for r in rows:
                existing_by_key[(r.strategy_id, r.code_hash, r.params_hash)] = r
            out: List[Dict[str, Any]] = []
            missing_sids: List[str] = []
            for sid in catalog.keys():
                code_h, params_h = expected_keys[sid]
                hit = existing_by_key.get((sid, code_h, params_h))
                if hit is not None:
                    if not skip_if_ready:
                        out.append(serialize_strategy_version(hit))
                else:
                    missing_sids.append(sid)
        finally:
            db.close()

        for sid in missing_sids:
            meta = catalog[sid]
            created = get_or_create_strategy_version(sid, params=meta.get("default_params") or {}, timeframe="1d")
            if not skip_if_ready:
                out.append(created)

        _registered_versions_ready_engine_id = id(database.engine)
        return out


def get_cumulative_trials(strategy_id: str, market: Optional[str] = None) -> int:
    """Return total historical parameter/backtest trials run for `strategy_id` (minimum 1)."""
    ensure_strategy_tables()
    db = SessionLocal()
    try:
        q = db.query(StrategyExperiment).filter(StrategyExperiment.strategy_id == strategy_id)
        if market:
            q = q.filter(StrategyExperiment.market == str(market).upper())
        rows = q.all()
        total = sum(max(1, int(r.trial_count_added or 1)) for r in rows)
        return max(1, total)
    finally:
        db.close()


def record_experiment_trial(
    *,
    strategy_id: str,
    experiment_type: str,
    symbol: str,
    timeframe: str = "1d",
    params: Optional[Dict[str, Any]] = None,
    strategy_version_id: Optional[int] = None,
    trial_count_added: int = 1,
    net_return_pct: Optional[float] = None,
    oos_return_pct: Optional[float] = None,
    sharpe_ratio: Optional[float] = None,
    oos_sharpe_ratio: Optional[float] = None,
    dsr_pct: Optional[float] = None,
    pbo: Optional[float] = None,
    max_drawdown_pct: Optional[float] = None,
    trade_count: int = 0,
    status: str = "EXPLORATORY",
    failure_reasons: Optional[Sequence[str]] = None,
    summary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Append an immutable trial record (including failures, grid searches & eliminations) to `strategy_experiments`."""
    ensure_strategy_tables()
    sym = str(symbol or "PORTFOLIO").strip().upper()
    mkt = normalize_market_code(sym)
    added = max(1, int(trial_count_added or 1))

    if strategy_version_id is None and strategy_id in get_available_strategies():
        try:
            ver = get_or_create_strategy_version(strategy_id, params=params, timeframe=timeframe, target_symbol=sym)
            strategy_version_id = ver["id"]
        except Exception:
            strategy_version_id = None

    db = SessionLocal()
    try:
        prev_rows = (
            db.query(StrategyExperiment.trial_count_added)
            .filter(StrategyExperiment.strategy_id == strategy_id)
            .all()
        )
        prev_total = sum(max(1, int(r[0] or 1)) for r in prev_rows)
        cum_trials = prev_total + added

        row = StrategyExperiment(
            experiment_uid=f"EXP-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}",
            strategy_id=strategy_id,
            strategy_version_id=strategy_version_id,
            experiment_type=str(experiment_type or "SINGLE_BACKTEST").upper()[:32],
            symbol=sym[:32],
            market=mkt[:16],
            timeframe=str(timeframe or "1d")[:16],
            params_json=_canonical_json(params or {}),
            trial_count_added=added,
            cumulative_trials=cum_trials,
            net_return_pct=round(float(net_return_pct), 2) if net_return_pct is not None else None,
            oos_return_pct=round(float(oos_return_pct), 2) if oos_return_pct is not None else None,
            sharpe_ratio=round(float(sharpe_ratio), 3) if sharpe_ratio is not None else None,
            oos_sharpe_ratio=round(float(oos_sharpe_ratio), 3) if oos_sharpe_ratio is not None else None,
            dsr_pct=round(float(dsr_pct), 2) if dsr_pct is not None else None,
            pbo=round(float(pbo), 4) if pbo is not None else None,
            max_drawdown_pct=round(float(max_drawdown_pct), 2) if max_drawdown_pct is not None else None,
            trade_count=max(0, int(trade_count or 0)),
            status=str(status or "EXPLORATORY").upper()[:24],
            failure_reasons_json=json.dumps(list(failure_reasons or []), ensure_ascii=False),
            summary_json=json.dumps(summary, ensure_ascii=False) if summary is not None else None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return serialize_experiment(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def list_experiment_trials(
    *,
    strategy_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    ensure_strategy_tables()
    lim = max(1, min(int(limit or 50), 200))
    db = SessionLocal()
    try:
        q = db.query(StrategyExperiment)
        if strategy_id:
            q = q.filter(StrategyExperiment.strategy_id == strategy_id)
        if status:
            q = q.filter(StrategyExperiment.status == status.upper())
        total_records = q.count()
        all_added = db.query(StrategyExperiment.trial_count_added, StrategyExperiment.status).all()
        total_trials_searched = sum(max(1, int(r[0] or 1)) for r in all_added)
        failed_or_elim = sum(1 for r in all_added if r[1] in ("FAIL", "ELIMINATED"))
        rows = q.order_by(StrategyExperiment.id.desc()).limit(lim).all()
        return {
            "total_records": total_records,
            "total_trials_searched": total_trials_searched,
            "failed_or_eliminated_count": failed_or_elim,
            "append_only": True,
            "items": [serialize_experiment(r) for r in rows],
        }
    finally:
        db.close()


def promote_version_to_shadow(
    version_id: int,
    *,
    symbol: Optional[str] = None,
    initial_capital: float = 100000.0,
    max_allowed_dd_pct: float = 12.0,
) -> Dict[str, Any]:
    """Promote a VALIDATED StrategyVersion into real-time zero-capital Shadow Trading (Stage 11)."""
    ensure_strategy_tables()
    ensure_shadow_tables()
    from trading.shadow_engine import create_shadow_session

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        if ver is None:
            raise LookupError("策略版本不存在。")
        report = current_validation(ver)
        if not validated_version(ver, report) or ver.lifecycle_state == "APPROVED_LIVE":
            raise ValueError("未通过当前规则的历史验证，禁止进入准入影子盘。")
        target_sym = resolve_symbol_identity(symbol or ver.target_symbol)["canonical"]
        if target_sym != report.symbol or ver.timeframe not in ("1d", "60m"):
            raise ValueError("标的或周期与验证报告不匹配，请重新验证。")
        execution = validation_inputs(report)["execution"]
        if execution["stop_loss_pct"] is None or execution["take_profit_pct"] is None:
            raise ValueError("模拟考核需要明确的止损与止盈设置，请按相同条件重新验证。")
        params = _parse_json(ver.params_json, {})
        exp = _parse_json(ver.expected_metrics_json, {}) or {}
        thresh = _parse_json(ver.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS)
    finally:
        db.close()

    shadow = create_shadow_session(
        {
            "name": f"{target_sym} · {ver.version_tag}",
            "symbol": target_sym,
            "strategy_id": ver.strategy_id,
            "strategy_version_id": ver.id,
            "strategy_params": params,
            "interval": ver.timeframe,
            "stop_loss_pct": execution["stop_loss_pct"],
            "take_profit_pct": execution["take_profit_pct"],
            "cooldown_bars": execution["cooldown_bars"],
            "initial_capital": initial_capital,
            "max_allowed_dd_pct": max_allowed_dd_pct,
            "min_graduation_trades": int(thresh.get("min_shadow_trades") or 10),
            "expected_return_pct": exp.get("oos_return_pct"),
            "expected_sharpe": exp.get("oos_sharpe"),
            "expected_win_rate_pct": exp.get("win_rate_pct"),
        }
    )

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        if ver is not None:
            ver.linked_shadow_session_id = shadow["id"]
            if ver.lifecycle_state == "VALIDATED":
                ver.lifecycle_state = "SHADOW_RUNNING"
            if not ver.target_symbol:
                ver.target_symbol = shadow["symbol"]
                ver.target_market = normalize_market_code(shadow["symbol"], shadow.get("market"))
            db.commit()
            db.refresh(ver)
            from trading.shadow_engine import get_shadow_session_detail

            return {"version": serialize_strategy_version(ver), "shadow_session": get_shadow_session_detail(shadow["id"])}
        raise LookupError("策略版本不存在。")
    finally:
        db.close()


def is_forward_session(ver: StrategyVersion, session: ShadowSession) -> bool:
    if session.id != ver.linked_shadow_session_id or session.strategy_version_id != ver.id:
        return False
    report = current_validation(ver)
    if not validated_version(ver, report):
        return False
    execution = validation_inputs(report)["execution"]
    return (
        not session.is_archived and session.closed_bars_only
        and session.created_at >= report.created_at
        and session.strategy_id == ver.strategy_id and session.symbol == report.symbol
        and session.interval == report.timeframe
        and _parse_json(session.strategy_params_json, None) == _parse_json(ver.params_json, None)
        and session.stop_loss_pct == execution["stop_loss_pct"]
        and session.take_profit_pct == execution["take_profit_pct"]
        and session.cooldown_bars == execution["cooldown_bars"]
    )


def forward_fill_time(session: ShadowSession, label: str) -> Optional[datetime]:
    """Compare the market's execution time with session creation in UTC, not the import time."""
    market = normalize_market_code(session.symbol, session.market)
    try:
        stamp = datetime.fromisoformat(label)
        if session.interval == "1d" and market != "CRYPTO":
            stamp = _session_bounds_utc(market, stamp.date())[0]
            if stamp is None:
                return None
        elif session.interval == "60m" and len(label) <= 10:
            return None
        elif stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=ZoneInfo(MARKET_TZ[market]))
        return stamp.astimezone(timezone.utc).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError):
        return None


def _forward_round_trips(sess: ShadowSession, trades: Sequence[ShadowTrade], now: datetime) -> int:
    opened = False
    closed = 0
    previous = None
    for trade in sorted(trades, key=lambda t: t.id):
        stamp = forward_fill_time(sess, trade.bar_label)
        if (trade.symbol != sess.symbol or stamp is None or stamp < sess.created_at
                or stamp > min(trade.created_at, now) or (previous and stamp <= previous)):
            # A mixed account's equity cannot prove the return of the forward subset.
            return 0
        previous = stamp
        if trade.action == "BUY":
            opened = True
        elif trade.action in ("SELL_EXIT", "SELL_STOP") and trade.pnl is not None and opened:
            opened = False
            closed += 1
    return closed


def inspect_shadow_gate_for_version(
    ver: StrategyVersion,
    db,
    *,
    sessions_by_id: Optional[Dict[int, ShadowSession]] = None,
    trades_by_session: Optional[Dict[int, List[ShadowTrade]]] = None,
) -> Dict[str, Any]:
    """Evaluate Stage 11 Shadow Verification gate for a StrategyVersion."""
    if sessions_by_id is None:
        ensure_shadow_tables()
    thresh = _parse_json(ver.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS)
    min_days = int(thresh.get("min_shadow_days") or 14)
    min_trades = int(thresh.get("min_shadow_trades") or 10)

    sess: Optional[ShadowSession] = None
    if ver.linked_shadow_session_id:
        sess = (sessions_by_id.get(int(ver.linked_shadow_session_id)) if sessions_by_id is not None
                else db.get(ShadowSession, ver.linked_shadow_session_id))
    if sess is None or not is_forward_session(ver, sess):
        return {
            "passed": False,
            "status": "PENDING",
            "reason_zh": f"尚未绑定实时影子交易会话（准入要求：≥{min_days} 天且 ≥{min_trades} 笔闭环成交）。",
            "elapsed_days": 0.0,
            "closed_trades": 0,
            "min_days": min_days,
            "min_trades": min_trades,
        }

    trades = (
        trades_by_session.get(int(sess.id), [])
        if trades_by_session is not None
        else db.query(ShadowTrade).filter_by(session_id=sess.id).all()
    )
    now = _utc_naive_now()
    closed_count = _forward_round_trips(sess, trades, now)
    elapsed_days = max(0.0, (now - sess.created_at).total_seconds() / 86400.0) if sess.created_at else 0.0
    ret_pct = round(
        ((float(sess.current_equity) - float(sess.initial_capital)) / max(float(sess.initial_capital), 1e-9)) * 100.0,
        2,
    )

    if sess.status == "KILLED_BY_MORTALITY":
        return {
            "passed": False,
            "status": "FAIL",
            "session_id": sess.id,
            "reason_zh": f"影子盘会话 #{sess.id} 已触发淘汰回撤红线（MaxDD {sess.max_drawdown_pct:.2f}%），严禁进入实盘。",
            "elapsed_days": round(elapsed_days, 1),
            "closed_trades": closed_count,
            "total_return_pct": ret_pct,
            "min_days": min_days,
            "min_trades": min_trades,
        }

    if elapsed_days < min_days or closed_count < min_trades:
        return {
            "passed": False,
            "status": "PENDING",
            "session_id": sess.id,
            "reason_zh": (
                f"影子盘 #{sess.id} 观察积累中：已运行 {elapsed_days:.1f}/{min_days} 天、"
                f"闭环成交 {closed_count}/{min_trades} 笔（当前净收益 {ret_pct:+.2f}%）。"
            ),
            "elapsed_days": round(elapsed_days, 1),
            "closed_trades": closed_count,
            "total_return_pct": ret_pct,
            "min_days": min_days,
            "min_trades": min_trades,
        }

    if ret_pct <= 0.0:
        return {
            "passed": False,
            "status": "FAIL",
            "session_id": sess.id,
            "reason_zh": f"影子盘 #{sess.id} 虽满期但净收益为负（{ret_pct:+.2f}%），未达实盘准入正期望要求。",
            "elapsed_days": round(elapsed_days, 1),
            "closed_trades": closed_count,
            "total_return_pct": ret_pct,
            "min_days": min_days,
            "min_trades": min_trades,
        }

    return {
        "passed": True,
        "status": "PASS",
        "session_id": sess.id,
        "reason_zh": f"影子盘 #{sess.id} 通过前向验真：运行 {elapsed_days:.1f} 天、闭环 {closed_count} 笔、净收益 {ret_pct:+.2f}%。",
        "elapsed_days": round(elapsed_days, 1),
        "closed_trades": closed_count,
        "total_return_pct": ret_pct,
        "min_days": min_days,
        "min_trades": min_trades,
    }


def approve_strategy_version_for_live(
    version_id: int,
    *,
    approved_by: str,
    approval_note: str = "",
) -> Dict[str, Any]:
    """Stage 12 Human Audit & Live Admission Gate — non-bypassable check of Stages 1–11."""
    ensure_strategy_tables()
    ensure_shadow_tables()
    reviewer = str(approved_by or "").strip()
    if len(reviewer) < 2:
        raise ValueError("实盘准入人工签署必须提供审核人标识（approved_by）。")

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        if ver is None:
            raise LookupError("策略版本不存在。")
        if ver.lifecycle_state in ("RETIRED", "PAUSED_DRIFT"):
            raise ValueError(f"策略版本处于 {ver.lifecycle_state} 状态，禁止授予实盘权限。")
        if int(ver.holdout_eval_count or 0) > 1:
            raise ValueError("该策略版本已重复触碰独立保留测试集（HOLDOUT_CONTAMINATED），违反防窥探铁律，禁止进入实盘。")

        latest_val = (
            db.query(StrategyValidationReport)
            .filter_by(strategy_version_id=ver.id)
            .order_by(StrategyValidationReport.id.desc())
            .first()
        )
        if not validated_version(ver, latest_val):
            raise ValueError("策略未通过第 1–10 阶可信历史与统计验真流水线，禁止人工越权放行实盘。")

        shadow_gate = inspect_shadow_gate_for_version(ver, db)
        if not shadow_gate["passed"]:
            raise ValueError(f"第 11 阶实时影子验证未达标：{shadow_gate['reason_zh']}")

        ver.lifecycle_state = "APPROVED_LIVE"
        ver.approved_by = reviewer[:64]
        ver.approved_at = _utc_naive_now()
        ver.approval_note = str(approval_note or "人工复核通过 12 阶全链路准入")[:320]
        db.commit()
        db.refresh(ver)
        return serialize_strategy_version(ver)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def serialize_strategy_approval(
    row: StrategyApproval,
    *,
    version_tag: Optional[str] = None,
    account_name: Optional[str] = None,
) -> Dict[str, Any]:
    now_naive = _utc_naive_now()
    expired = bool(row.expires_at is not None and row.expires_at <= now_naive)
    revoked = row.revoked_at is not None
    status = "REVOKED" if revoked else ("EXPIRED" if expired else "ACTIVE")
    return {
        "id": row.id,
        "approval_uid": row.approval_uid,
        "strategy_version_id": row.strategy_version_id,
        "version_tag": version_tag,
        "strategy_id": row.strategy_id,
        "account_id": row.account_id,
        "account_name": account_name,
        "allowed_symbols": _parse_json(row.allowed_symbols_json, []),
        "max_capital": round(float(row.max_capital or 0.0), 2),
        "max_risk_per_trade_pct": round(float(row.max_risk_per_trade_pct or 1.0), 2),
        "status": status,
        "is_active": status == "ACTIVE",
        "approved_by": row.approved_by,
        "approval_note": row.approval_note,
        "issued_at": _iso_utc(row.issued_at),
        "expires_at": _iso_utc(row.expires_at),
        "revoked_at": _iso_utc(row.revoked_at),
        "revoked_by": row.revoked_by,
        "revoke_reason": row.revoke_reason,
    }


def create_strategy_approval(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Issue a scoped per-strategy live authorization `(strategy_version_id, account_id, allowed_symbols, max_capital)`."""
    from datetime import timedelta
    from database import ensure_trading_tables
    from models.trading import BrokerAccount

    ensure_strategy_tables()
    ensure_trading_tables()
    ensure_bot_tables()

    ver_id_raw = payload.get("strategy_version_id")
    acct_id_raw = payload.get("account_id")
    if ver_id_raw in (None, "") or acct_id_raw in (None, ""):
        raise ValueError("签发分策略实盘授权必须指定 strategy_version_id 与 account_id。")
    ver_id = int(ver_id_raw)
    acct_id = int(acct_id_raw)

    reviewer = str(payload.get("approved_by") or "").strip()
    if len(reviewer) < 2:
        raise ValueError("签发分策略实盘授权必须提供审核人标识（approved_by）。")

    raw_syms = payload.get("allowed_symbols")
    if isinstance(raw_syms, str):
        tokens = [s.strip() for s in raw_syms.replace("，", ",").split(",") if s.strip()]
    elif isinstance(raw_syms, list):
        tokens = [str(s).strip() for s in raw_syms if str(s).strip()]
    else:
        tokens = []
    allowed_symbols: List[str] = []
    for tok in tokens:
        canon = resolve_symbol_identity(tok)["canonical"]
        if canon not in allowed_symbols:
            allowed_symbols.append(canon)
    if not allowed_symbols:
        raise ValueError("分策略实盘授权必须至少限定 1 只白名单标的（allowed_symbols）。")

    max_capital = float(payload.get("max_capital") or 0.0)
    if max_capital <= 0:
        raise ValueError("策略最大分配本金（max_capital）必须大于 0。")

    max_risk_pct = float(payload.get("max_risk_per_trade_pct") if payload.get("max_risk_per_trade_pct") is not None else 1.0)
    if not (0.1 <= max_risk_pct <= 5.0):
        raise ValueError("单笔风险上限（max_risk_per_trade_pct）须在 0.1% ~ 5.0% 之间。")

    valid_days_raw = payload.get("valid_days")
    expires_at: Optional[datetime] = None
    if valid_days_raw not in (None, ""):
        vd = int(valid_days_raw)
        if vd <= 0 or vd > 365:
            raise ValueError("授权有效天数（valid_days）须在 1 ~ 365 天之间。")
        expires_at = _utc_naive_now() + timedelta(days=vd)

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=ver_id).first()
        if ver is None:
            raise LookupError("策略版本不存在。")
        if ver.lifecycle_state != "APPROVED_LIVE" or not validated_version(ver):
            raise ValueError(
                f"策略版本 {ver.version_tag} 当前状态为 {ver.lifecycle_state}（尚未通过 12 阶全链路准入 APPROVED_LIVE），"
                "禁止签发分策略实盘资金授权！"
            )
        acct = db.query(BrokerAccount).filter_by(id=acct_id).first()
        if acct is None:
            raise LookupError("指定的交易账户不存在。")

        # Supersede any prior active approval on the same (strategy_version_id, account_id)
        now_naive = _utc_naive_now()
        for prev in (
            db.query(StrategyApproval)
            .filter(
                StrategyApproval.strategy_version_id == ver.id,
                StrategyApproval.account_id == acct.id,
                StrategyApproval.revoked_at.is_(None),
            )
            .all()
        ):
            prev.revoked_at = now_naive
            prev.revoked_by = reviewer[:64]
            prev.revoke_reason = "由新签发授权记录自动替换"

        uid = f"APPR-{ver.strategy_id[:16].upper()}-{uuid.uuid4().hex[:10].upper()}"
        row = StrategyApproval(
            approval_uid=uid,
            strategy_version_id=ver.id,
            strategy_id=ver.strategy_id,
            account_id=acct.id,
            allowed_symbols_json=json.dumps(allowed_symbols, ensure_ascii=False),
            max_capital=max_capital,
            max_risk_per_trade_pct=max_risk_pct,
            approved_by=reviewer[:64],
            approval_note=str(payload.get("approval_note") or "人工签署分策略实盘独立授权")[:350],
            issued_at=now_naive,
            expires_at=expires_at,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return serialize_strategy_approval(row, version_tag=ver.version_tag, account_name=acct.name)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def revoke_strategy_approval(
    approval_id: int,
    *,
    revoked_by: str = "admin",
    reason: str = "人工主动吊销分策略实盘授权",
) -> Dict[str, Any]:
    """Revoke a StrategyApproval and immediately halt any RUNNING live bots bound to it."""
    from database import ensure_trading_tables
    from models.trading import BrokerAccount

    ensure_strategy_tables()
    ensure_trading_tables()
    ensure_bot_tables()

    db = SessionLocal()
    try:
        row = db.query(StrategyApproval).filter_by(id=int(approval_id)).first()
        if row is None:
            raise LookupError("实盘授权记录不存在。")
        if row.revoked_at is None:
            row.revoked_at = _utc_naive_now()
            row.revoked_by = str(revoked_by or "admin").strip()[:64]
            row.revoke_reason = str(reason or "人工主动吊销分策略实盘授权").strip()[:350]

        halted = 0
        for bot in (
            db.query(TradingBot)
            .filter(
                TradingBot.account_id == row.account_id,
                TradingBot.strategy_version_id == row.strategy_version_id,
                TradingBot.status == "RUNNING",
            )
            .all()
        ):
            bot.status = "HALTED_BY_RISK"
            bot.halt_reason = f"分策略实盘授权 {row.approval_uid} 已吊销：{row.revoke_reason}"[:300]
            halted += 1

        ver = db.query(StrategyVersion).filter_by(id=row.strategy_version_id).first()
        acct = db.query(BrokerAccount).filter_by(id=row.account_id).first()
        db.commit()
        db.refresh(row)
        out = serialize_strategy_approval(
            row,
            version_tag=ver.version_tag if ver else None,
            account_name=acct.name if acct else None,
        )
        out["halted_bots"] = halted
        return out
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def list_strategy_approvals(
    *,
    account_id: Optional[int] = None,
    strategy_version_id: Optional[int] = None,
    active_only: bool = False,
) -> Dict[str, Any]:
    from database import ensure_trading_tables
    from models.trading import BrokerAccount

    ensure_strategy_tables()
    ensure_trading_tables()
    db = SessionLocal()
    try:
        q = db.query(StrategyApproval)
        if account_id is not None:
            q = q.filter(StrategyApproval.account_id == int(account_id))
        if strategy_version_id is not None:
            q = q.filter(StrategyApproval.strategy_version_id == int(strategy_version_id))
        rows = q.order_by(StrategyApproval.id.desc()).limit(200).all()
        ver_map = {v.id: v.version_tag for v in db.query(StrategyVersion).all()}
        acct_map = {a.id: a.name for a in db.query(BrokerAccount).all()}
        items = [
            serialize_strategy_approval(
                r,
                version_tag=ver_map.get(r.strategy_version_id),
                account_name=acct_map.get(r.account_id),
            )
            for r in rows
        ]
        if active_only:
            items = [it for it in items if it["is_active"]]
        return {
            "count": len(items),
            "active_count": sum(1 for it in items if it["is_active"]),
            "items": items,
        }
    finally:
        db.close()


def verify_strategy_live_approval(
    db,
    *,
    account_id: int,
    account_environment: str,
    strategy_id: Optional[str],
    strategy_version_id: Optional[int] = None,
    approval_id: Optional[int] = None,
    symbol: Optional[str] = None,
    symbols: Optional[Sequence[str]] = None,
    order_notional: Optional[float] = None,
    risk_per_trade_pct: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Non-bypassable M4 gate: LIVE strategy orders/bots require an ACTIVE scoped StrategyApproval."""
    if str(account_environment or "").upper() != "LIVE":
        return None
    if not strategy_id and strategy_version_id is None and approval_id is None:
        return None

    ensure_strategy_tables()
    ver: Optional[StrategyVersion] = None
    if strategy_version_id is not None:
        ver = db.query(StrategyVersion).filter_by(id=int(strategy_version_id)).first()
    if ver is None and strategy_id:
        ver = (
            db.query(StrategyVersion)
            .filter_by(strategy_id=strategy_id, lifecycle_state="APPROVED_LIVE")
            .order_by(StrategyVersion.id.desc())
            .first()
        )
    if ver is None or ver.lifecycle_state != "APPROVED_LIVE" or not validated_version(ver):
        cur_state = ver.lifecycle_state if ver is not None else "UNVALIDATED"
        raise ValueError(
            f"实盘准入拦截：策略 {strategy_id or strategy_version_id} 当前状态为 {cur_state}（未完成 12 阶验真与人工签署 APPROVED_LIVE），"
            "严禁接入真实资金账户（LIVE）！"
        )

    q = db.query(StrategyApproval).filter(
        StrategyApproval.strategy_version_id == ver.id,
        StrategyApproval.account_id == int(account_id),
        StrategyApproval.revoked_at.is_(None),
    )
    if approval_id is not None:
        q = q.filter(StrategyApproval.id == int(approval_id))
    appr = q.order_by(StrategyApproval.id.desc()).first()
    if appr is None:
        raise ValueError(
            f"实盘策略独立授权拦截：策略版本 {ver.version_tag} 尚未针对实盘账户 #{account_id} 签发有效 StrategyApproval（全局 LIVE_AUTO 不能替代分策略独立授权）！"
        )

    now_naive = _utc_naive_now()
    if appr.expires_at is not None and appr.expires_at <= now_naive:
        raise ValueError(
            f"实盘策略独立授权拦截：授权单 {appr.approval_uid} 已过期（{_iso_utc(appr.expires_at)}），请重新审核续签。"
        )

    allowed_syms = [str(s).upper() for s in _parse_json(appr.allowed_symbols_json, [])]
    check_syms: List[str] = []
    if symbol:
        check_syms.append(str(symbol).strip().upper())
    if symbols:
        check_syms.extend(str(s).strip().upper() for s in symbols if str(s).strip())
    for cs in check_syms:
        if cs not in allowed_syms:
            raise ValueError(
                f"实盘策略独立授权拦截：标的 {cs} 不在授权单 {appr.approval_uid} 的允许范围（{', '.join(allowed_syms)}）内。"
            )

    if order_notional is not None and float(order_notional) > float(appr.max_capital) + 1e-6:
        raise ValueError(
            f"实盘策略独立授权拦截：委托名义金额 {float(order_notional):,.2f} 超过该策略授权上限 {float(appr.max_capital):,.2f}（{appr.approval_uid}）。"
        )

    if risk_per_trade_pct is not None and float(risk_per_trade_pct) > float(appr.max_risk_per_trade_pct) + 1e-6:
        raise ValueError(
            f"实盘策略独立授权拦截：单笔风险比例 {float(risk_per_trade_pct):.2f}% 超过授权上限 {float(appr.max_risk_per_trade_pct):.2f}%（{appr.approval_uid}）。"
        )

    return serialize_strategy_approval(appr, version_tag=ver.version_tag)


def retire_strategy_version(version_id: int, *, reason: str) -> Dict[str, Any]:
    """Retire an invalidated or underperforming StrategyVersion, revoke approvals & pause bound shadow/bot sessions."""
    ensure_strategy_tables()
    ensure_shadow_tables()
    ensure_bot_tables()
    why = str(reason or "研究/实盘表现不达标，主动淘汰下线").strip()[:300]

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        if ver is None:
            raise LookupError("策略版本不存在。")
        ver.lifecycle_state = "RETIRED"
        ver.retired_reason = why

        now_naive = _utc_naive_now()
        for appr in db.query(StrategyApproval).filter_by(strategy_version_id=ver.id, revoked_at=None).all():
            appr.revoked_at = now_naive
            appr.revoked_by = "system:retire"
            appr.revoke_reason = f"策略版本已退役：{why}"[:350]

        for sess in db.query(ShadowSession).filter_by(strategy_version_id=ver.id, status="RUNNING").all():
            sess.status = "PAUSED"
            sess.last_note = f"绑定策略版本已淘汰退役：{why}"[:250]

        for bot in db.query(TradingBot).filter_by(strategy_version_id=ver.id, status="RUNNING").all():
            bot.status = "HALTED_BY_RISK"
            bot.halt_reason = f"绑定策略版本已淘汰退役：{why}"[:300]

        db.commit()
        db.refresh(ver)
        return serialize_strategy_version(ver)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def evaluate_strategy_drift_and_health(*, dispatch_notifications: bool = True) -> Dict[str, Any]:
    """Compare real-time Shadow & Signal Ledger outcomes against OOS expected metrics.

    Automatically pauses drifting versions (`PAUSED_DRIFT`), revokes active StrategyApprovals,
    halts bound running bots, and dispatches immediate L1 `STRATEGY_INVALIDATION` notifications.
    """
    ensure_strategy_tables()
    ensure_shadow_tables()
    ensure_bot_tables()
    ensure_monitor_tables()

    events_recorded: List[Dict[str, Any]] = []
    auto_paused_versions: List[str] = []

    db = SessionLocal()
    try:
        versions = (
            db.query(StrategyVersion)
            .filter(StrategyVersion.lifecycle_state.in_(list(FORMAL_SIGNAL_STATES)))
            .all()
        )
        for ver in versions:
            if not validated_version(ver):
                continue
            exp = _parse_json(ver.expected_metrics_json, {}) or {}
            thresh = _parse_json(ver.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS)
            max_ret_drift = float(thresh.get("max_return_drift_pct") or 12.0)
            max_dd_excess = float(thresh.get("max_dd_excess_pct") or 5.0)

            if exp.get("oos_return_pct") is None or exp.get("oos_max_dd_pct") is None:
                continue
            exp_ret = float(exp["oos_return_pct"])
            exp_dd = float(exp["oos_max_dd_pct"])

            sessions = db.query(ShadowSession).filter_by(id=ver.linked_shadow_session_id).all()
            for sess in sessions:
                if not is_forward_session(ver, sess):
                    continue
                trades = db.query(ShadowTrade).filter_by(session_id=sess.id).all()
                closed = [t for t in trades if t.pnl is not None]
                act_ret = round(
                    ((float(sess.current_equity) - float(sess.initial_capital)) / max(float(sess.initial_capital), 1e-9))
                    * 100.0,
                    2,
                )
                act_dd = round(float(sess.max_drawdown_pct or 0.0), 2)
                ret_drift = round(act_ret - exp_ret, 2)

                killed = sess.status == "KILLED_BY_MORTALITY"
                dd_breach = act_dd > (exp_dd + max_dd_excess)
                ret_breach = len(closed) >= 3 and ret_drift <= -max_ret_drift

                if killed or dd_breach or ret_breach:
                    severity = "CRITICAL_AUTO_PAUSED"
                    action_taken = "VERSION_PAUSED_APPROVALS_REVOKED_AND_BOTS_HALTED"
                    detail = (
                        f"策略 {ver.version_tag} 在 {sess.symbol} 发生严重实盘/影子负向漂移："
                        f"实际收益 {act_ret:+.2f}% vs 样本外预期 {exp_ret:+.2f}%（偏差 {ret_drift:+.2f}%），"
                        f"实际回撤 {act_dd:.2f}% vs 预期回撤 {exp_dd:.2f}%。已自动冻结策略版本、吊销实盘授权并停机关联机器人。"
                    )
                    ver.lifecycle_state = "PAUSED_DRIFT"
                    auto_paused_versions.append(ver.version_tag)
                    now_naive = _utc_naive_now()
                    for appr in db.query(StrategyApproval).filter_by(strategy_version_id=ver.id, revoked_at=None).all():
                        appr.revoked_at = now_naive
                        appr.revoked_by = "system:drift_guard"
                        appr.revoke_reason = detail[:350]
                    for bot in db.query(TradingBot).filter_by(strategy_version_id=ver.id, status="RUNNING").all():
                        bot.status = "HALTED_BY_RISK"
                        bot.halt_reason = detail[:300]
                elif len(closed) >= 2 and (ret_drift <= -0.6 * max_ret_drift or act_dd > exp_dd):
                    severity = "WARN"
                    action_taken = "WATCH_CLOSELY"
                    detail = (
                        f"策略 {ver.version_tag} ({sess.symbol}) 出现早期绩效衰减："
                        f"实际收益 {act_ret:+.2f}%（较样本外预期偏离 {ret_drift:+.2f}%），回撤 {act_dd:.2f}%。"
                    )
                else:
                    continue

                ev = StrategyDriftEvent(
                    strategy_id=ver.strategy_id,
                    strategy_version_id=ver.id,
                    source_type="SHADOW",
                    symbol=sess.symbol,
                    expected_return_pct=exp_ret,
                    actual_return_pct=act_ret,
                    return_drift_pct=ret_drift,
                    expected_max_dd_pct=exp_dd,
                    actual_max_dd_pct=act_dd,
                    severity=severity,
                    action_taken=action_taken,
                    detail_zh=detail[:420],
                )
                db.add(ev)
                db.flush()
                events_recorded.append(serialize_drift_event(ev))

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    # Immediate L1 notification outside DB transaction for any auto-paused strategy!
    if dispatch_notifications:
        for item in events_recorded:
            if item["severity"] == "CRITICAL_AUTO_PAUSED":
                try:
                    from services.realtime_monitor import upsert_signal_event

                    upsert_signal_event(
                        {
                            "symbol": item["symbol"],
                            "market": normalize_market_code(item["symbol"]),
                            "category": "RISK_SYSTEM",
                            "signal_tier": "PROTECTIVE_RISK",
                            "strategy_id": item["strategy_id"],
                            "strategy_name": f"DriftGuard:{item['strategy_id']}",
                            "direction": "RISK",
                            "level": "L1",
                            "title": f"策略失效停机预警：{item['strategy_id']} ({item['symbol']})",
                            "trigger_basis": item["detail_zh"],
                            "invalidation_condition": "须重新完成参数复盘并通过 12 阶验证生成新策略版本后方可恢复",
                            "data_source": "strategy_drift_monitor",
                            "data_quality": "REALTIME",
                            "risk_note": "策略实际表现显著偏离历史样本外预期，系统已自动熔断该版本正式信号与关联交易机器人。",
                        },
                        dispatch_notifications=True,
                    )
                except Exception as exc:
                    logger.warning("Strategy drift L1 notification failed: %s", exc)

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "events_count": len(events_recorded),
        "auto_paused_versions": auto_paused_versions,
        "events": events_recorded,
    }


def _invalidate_strategy_overview_cache(*_args: Any, **_kwargs: Any) -> None:
    try:
        from data_gateway.gateway import gateway

        gateway.cache.invalidate_prefix("strategy_lab:overview:")
    except Exception:
        pass


from sqlalchemy import event as _sa_event

for _strat_cache_model in (
    StrategyVersion,
    StrategyValidationReport,
    StrategyExperiment,
    StrategyDriftEvent,
    ShadowSession,
    ShadowTrade,
):
    _sa_event.listen(_strat_cache_model, "after_insert", _invalidate_strategy_overview_cache)
    _sa_event.listen(_strat_cache_model, "after_update", _invalidate_strategy_overview_cache)
    _sa_event.listen(_strat_cache_model, "after_delete", _invalidate_strategy_overview_cache)


def build_strategy_leaderboard_and_triage() -> Dict[str, Any]:
    """Build objective Strategy Research Center leaderboard & Continue-vs-Retire governance triage."""
    ensure_strategy_tables()
    ensure_shadow_tables()

    db_dialect = getattr(database.engine.dialect, "name", "unknown")
    use_remote_cache = db_dialect != "sqlite" and not os.environ.get("PYTEST_CURRENT_TEST")
    cache_key = f"strategy_lab:overview:{id(database.engine)}"
    if use_remote_cache:
        from data_gateway.gateway import gateway

        cached = gateway.cache.get(cache_key)
        if isinstance(cached, dict):
            return dict(cached)

    read_only_guard = database.is_db_read_only_guard_enabled()
    if not read_only_guard:
        ensure_registered_strategy_versions(skip_if_ready=True)

    db = SessionLocal()
    try:
        versions = db.query(StrategyVersion).order_by(StrategyVersion.updated_at.desc(), StrategyVersion.id.desc()).all()
        if not read_only_guard and len(versions) < len(get_available_strategies()):
            db.close()
            ensure_registered_strategy_versions(skip_if_ready=False)
            db = SessionLocal()
            versions = db.query(StrategyVersion).order_by(StrategyVersion.updated_at.desc(), StrategyVersion.id.desc()).all()
        all_validations = db.query(StrategyValidationReport).order_by(StrategyValidationReport.id.asc()).all()
        validations = {r.id: r for r in all_validations}

        # Bulk-load shadow sessions & trades once instead of 2-3 N+1 queries per StrategyVersion
        all_sessions = db.query(ShadowSession).order_by(ShadowSession.id.asc()).all()
        sessions_by_id: Dict[int, ShadowSession] = {int(s.id): s for s in all_sessions}
        trades_by_session: Dict[int, List[ShadowTrade]] = {}
        if all_sessions:
            sess_ids = list(sessions_by_id.keys())
            for tr in db.query(ShadowTrade).filter(ShadowTrade.session_id.in_(sess_ids)).all():
                trades_by_session.setdefault(int(tr.session_id), []).append(tr)

        trial_counts_by_strat: Dict[str, int] = {}
        failed_by_strat: Dict[str, int] = {}
        all_exps = db.query(StrategyExperiment).all()
        for ex in all_exps:
            trial_counts_by_strat[ex.strategy_id] = trial_counts_by_strat.get(ex.strategy_id, 0) + max(
                1, int(ex.trial_count_added or 1)
            )
            if ex.status in ("FAIL", "ELIMINATED"):
                failed_by_strat[ex.strategy_id] = failed_by_strat.get(ex.strategy_id, 0) + 1

        recent_drifts = (
            db.query(StrategyDriftEvent)
            .order_by(StrategyDriftEvent.id.desc())
            .limit(15)
            .all()
        )
        drift_by_ver: Dict[int, StrategyDriftEvent] = {}
        for d in reversed(recent_drifts):
            if d.strategy_version_id:
                drift_by_ver[d.strategy_version_id] = d

        leaderboard: List[Dict[str, Any]] = []
        verified_active: List[Dict[str, Any]] = []
        continue_research: List[Dict[str, Any]] = []
        retire_recommended: List[Dict[str, Any]] = []

        for ver in versions:
            val = validations.get(ver.latest_validation_id)
            v_dict = serialize_strategy_version(ver, val)
            if v_dict["validation_stale"]:
                val = None
            shadow_gate = inspect_shadow_gate_for_version(
                ver,
                db,
                sessions_by_id=sessions_by_id,
                trades_by_session=trades_by_session,
            )
            drift = drift_by_ver.get(ver.id)
            cum_trials = trial_counts_by_strat.get(ver.strategy_id, 0)

            oos_sharpe = val.oos_sharpe if val else None
            dsr_pct = val.dsr_pct if val else None
            pbo = val.pbo if val else None
            stress_2x = val.stress_2x_return_pct if val else None
            oos_ret = val.oos_return_pct if val else None

            # Objective composite credibility score (0..100) — rewards OOS Sharpe, DSR, low PBO, 2x cost survival & shadow proof
            credibility = 0.0
            if val is not None:
                s_term = max(-20.0, min(35.0, float(oos_sharpe or 0.0) * 20.0))
                dsr_term = max(0.0, min(25.0, float(dsr_pct or 0.0) * 0.25))
                pbo_term = max(0.0, min(20.0, (1.0 - min(1.0, float(pbo if pbo is not None else 0.5))) * 20.0))
                stress_term = 10.0 if (stress_2x is not None and stress_2x > 0.0) else 0.0
                shadow_term = 10.0 if shadow_gate["passed"] else (4.0 if shadow_gate["status"] == "PENDING" and val.core_10_passed else 0.0)
                credibility = round(max(0.0, min(100.0, s_term + dsr_term + pbo_term + stress_term + shadow_term)), 1)

            entry = {
                **v_dict,
                "cumulative_trials": cum_trials,
                "failed_experiments": failed_by_strat.get(ver.strategy_id, 0),
                "credibility_score": credibility,
                "validation_summary": (
                    {
                        "validation_id": val.id,
                        "symbol": val.symbol,
                        "overall_status": val.overall_status,
                        "passed_stages_count": val.passed_stages_count,
                        "core_10_passed": bool(val.core_10_passed),
                        "oos_return_pct": oos_ret,
                        "oos_sharpe": oos_sharpe,
                        "dsr_pct": dsr_pct,
                        "pbo": pbo,
                        "stress_2x_return_pct": stress_2x,
                        "recommendation": val.recommendation,
                        "recommendation_zh": val.recommendation_zh,
                        "validated_at": _iso_utc(val.created_at),
                    }
                    if val is not None
                    else None
                ),
                "shadow_gate": shadow_gate,
                "latest_drift": serialize_drift_event(drift) if drift else None,
            }
            leaderboard.append(entry)

            # Triage into Verified Active vs Continue Research vs Retire Recommended
            should_retire = (
                ver.lifecycle_state in ("RETIRED", "PAUSED_DRIFT")
                or shadow_gate["status"] == "FAIL"
                or (val is not None and val.overall_status == "HOLDOUT_CONTAMINATED")
                or (val is not None and val.recommendation == "RETIRE")
                or (val is not None and pbo is not None and pbo > 0.60)
                or (cum_trials >= 8 and val is not None and (oos_sharpe or 0.0) <= 0.0)
            )
            if should_retire:
                reason_zh = (
                    ver.retired_reason
                    or (drift.detail_zh if drift and drift.severity == "CRITICAL_AUTO_PAUSED" else None)
                    or (val.recommendation_zh if val else None)
                    or shadow_gate["reason_zh"]
                )
                retire_recommended.append({**entry, "triage_bucket": "RETIRE_RECOMMENDED", "triage_reason_zh": reason_zh})
            elif v_dict["can_emit_formal_signal"]:
                verified_active.append(
                    {
                        **entry,
                        "triage_bucket": "VERIFIED_ACTIVE",
                        "triage_reason_zh": (
                            val.recommendation_zh
                            if val and val.recommendation_zh
                            else f"处于 {ver.lifecycle_state} 阶段，具备正式策略跟踪资格。"
                        ),
                    }
                )
            else:
                reason_zh = (
                    val.recommendation_zh
                    if val and val.recommendation_zh
                    else STALE_REASON if v_dict["validation_stale"] else "尚未完成历史验证，仅供研究观察。"
                )
                continue_research.append({**entry, "triage_bucket": "CONTINUE_RESEARCH", "triage_reason_zh": reason_zh})

        leaderboard.sort(
            key=lambda x: (
                1 if x["lifecycle_state"] in FORMAL_SIGNAL_STATES else 0,
                float(x["credibility_score"] or 0.0),
                float((x.get("validation_summary") or {}).get("oos_sharpe") or -99.0),
            ),
            reverse=True,
        )

        total_trials_searched = sum(trial_counts_by_strat.values())
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "counts": {
                "total_versions": len(leaderboard),
                "verified_active": len(verified_active),
                "approved_live": sum(1 for v in leaderboard if v["lifecycle_state"] == "APPROVED_LIVE"),
                "continue_research": len(continue_research),
                "retire_recommended": len(retire_recommended),
                "total_experiments_logged": len(all_exps),
                "total_trials_searched": total_trials_searched,
                "active_drift_alerts": sum(1 for d in recent_drifts if d.severity in ("WARN", "CRITICAL_AUTO_PAUSED")),
            },
            "frozen_default_thresholds": DEFAULT_FROZEN_THRESHOLDS,
            "leaderboard": leaderboard,
            "triage": {
                "verified_active": verified_active,
                "continue_research": continue_research,
                "retire_recommended": retire_recommended,
            },
            "recent_drift_events": [serialize_drift_event(d) for d in recent_drifts],
        }
        if use_remote_cache:
            from data_gateway.gateway import gateway

            gateway.cache.set(cache_key, payload, ttl_seconds=15)
        return payload
    finally:
        db.close()
