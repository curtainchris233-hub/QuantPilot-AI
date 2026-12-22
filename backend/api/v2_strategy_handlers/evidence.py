"""Database evidence shared by comparison, verification and mortality."""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional

import database
from backtest.strategies import get_available_strategies
from models.market_manifest import ParquetSnapshotManifest
from models.shadow import ShadowSession, ShadowTrade
from models.strategy_registry import StrategyExperiment, StrategyValidationReport, StrategyVersion
from strategy_lab.registry import compute_strategy_code_hash
from strategy_lab.verifier import compute_indicator_manifest_hash, evaluate_validation_integrity

from .models import LEGACY_ZERO_TRADE_SENTINEL


def _safe_float(val: Any, digits: int = 4) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        if not math.isfinite(f) or f <= LEGACY_ZERO_TRADE_SENTINEL:
            return None
        return round(f, digits)
    except (TypeError, ValueError):
        return None


def _read_db_strategy_snapshot() -> Dict[str, Any]:
    """Read live SQLite strategy versions, validations, experiments, shadow sessions, and Parquet manifests."""
    snapshot: Dict[str, Any] = {
        "versions": [],
        "validations": [],
        "experiments_by_strategy": {},
        "shadow_sessions": [],
        "shadow_trades_by_session": {},
        "latest_parquet_sha256": None,
        "revoked_versions": [],
    }
    try:
        database.ensure_strategy_tables()
        database.ensure_shadow_tables()
        db = database.SessionLocal()
    except Exception:
        return snapshot

    try:
        cur_ind_hash = compute_indicator_manifest_hash()
        versions = db.query(StrategyVersion).all()
        validations = (
            db.query(StrategyValidationReport)
            .order_by(StrategyValidationReport.created_at.desc(), StrategyValidationReport.id.desc())
            .all()
        )
        experiments = db.query(StrategyExperiment).all()
        shadow_sessions = db.query(ShadowSession).all()
        shadow_trades = db.query(ShadowTrade).all()

        manifest_sha = None
        try:
            latest_manifest = (
                db.query(ParquetSnapshotManifest)
                .order_by(ParquetSnapshotManifest.id.desc())
                .first()
            )
            if latest_manifest is not None:
                raw_sha = getattr(latest_manifest, "snapshot_sha256", None)
                if isinstance(raw_sha, str) and len(raw_sha) == 64:
                    manifest_sha = raw_sha
        except Exception:
            manifest_sha = None

        exp_totals: Dict[str, int] = {}
        for exp in experiments:
            sid = str(exp.strategy_id or "")
            exp_totals[sid] = max(
                exp_totals.get(sid, 0) + int(exp.trial_count_added or 1),
                int(exp.cumulative_trials or 0),
            )

        trades_by_sess: Dict[int, List[ShadowTrade]] = {}
        for tr in shadow_trades:
            trades_by_sess.setdefault(int(tr.session_id), []).append(tr)

        latest_val_by_ver_id: Dict[int, StrategyValidationReport] = {}
        for val_row in validations:
            vid = int(val_row.strategy_version_id)
            if vid not in latest_val_by_ver_id:
                latest_val_by_ver_id[vid] = val_row

        def _extract_val_inputs(val_row: Optional[StrategyValidationReport]) -> Dict[str, Any]:
            if val_row is None or not val_row.stages_json:
                return {}
            try:
                st_list = json.loads(val_row.stages_json)
                if st_list and isinstance(st_list[0], dict):
                    vi = (st_list[0].get("metrics") or {}).get("validation_inputs")
                    if isinstance(vi, dict):
                        return vi
            except Exception:
                return {}
            return {}

        catalog = get_available_strategies()

        def _resolve_current_code_hash(sid: Optional[str]) -> str:
            if not sid:
                return ""
            meta = catalog.get(str(sid))
            if not isinstance(meta, dict) or "class" not in meta:
                return ""
            try:
                return compute_strategy_code_hash(meta["class"])
            except Exception:
                return ""

        revoked_versions: List[Dict[str, Any]] = []
        for ver in versions:
            cur_code = _resolve_current_code_hash(ver.strategy_id)
            val_inputs = _extract_val_inputs(latest_val_by_ver_id.get(int(ver.id)))
            integrity = evaluate_validation_integrity(
                {
                    "lifecycle_state": ver.lifecycle_state,
                    "code_hash": ver.code_hash,
                    "validation_inputs": val_inputs,
                },
                current_code_hash=cur_code,
                current_indicator_hash=cur_ind_hash,
            )
            if integrity["revoked"]:
                revoked_versions.append(
                    {
                        "version": ver,
                        "integrity": integrity,
                    }
                )

        snapshot["versions"] = versions
        snapshot["validations"] = validations
        snapshot["experiments_by_strategy"] = exp_totals
        snapshot["shadow_sessions"] = shadow_sessions
        snapshot["shadow_trades_by_session"] = trades_by_sess
        snapshot["latest_parquet_sha256"] = manifest_sha
        snapshot["revoked_versions"] = revoked_versions
    except Exception:
        return snapshot
    finally:
        db.close()

    return snapshot
