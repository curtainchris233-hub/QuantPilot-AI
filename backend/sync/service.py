"""Versioned Local-Cloud Sync Service & Independent Cloud Experiment Re-Verification (S01-S03 / F17)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import re
import threading
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
import uuid

from sqlalchemy.exc import IntegrityError

from config import get_effective_runtime_mode, settings
from jobs.runner import _normalize_canonical_json_obj, compute_canonical_result_sha256
from models.sync import (
    ExperimentSyncSubmission,
    SyncChangeLog,
    SyncObjectState,
    SyncOperationLog,
)
from security.local_auth import QuantPilotHttpError

logger = logging.getLogger(__name__)

SYNC_SCHEMA_VERSION = "1.1"
MIN_CLIENT_VERSION = "2.0.0"
SERVER_VERSION = settings.APP_VERSION

ALLOWED_SYNC_OBJECTS: Tuple[str, ...] = (
    "watchlist",
    "research_draft",
    "workspace_layout",
    "personal_filter",
    "research_note",
    "preferences",
)
ALLOWED_SYNC_OBJECTS_SET = frozenset(ALLOWED_SYNC_OBJECTS)

READONLY_CLOUD_OBJECTS: Tuple[str, ...] = (
    "strategy_version",
    "validation_report",
    "risk_policy",
    "strategy_approval",
    "execution_order",
    "daily_report",
    "monitor_event",
)

FORBIDDEN_FORMAL_SYNC_OBJECTS = frozenset(
    {
        "strategy_version",
        "risk_policy",
        "strategy_approval",
        "execution_order",
        "validation_report",
        "broker_account",
        "trading_bot",
        "kill_switch",
        "daily_report",
        "monitor_event",
        "signal_event",
    }
)

REQUIRED_EXPERIMENT_MANIFEST_FIELDS: Tuple[str, ...] = (
    "schema_version",
    "experiment_id",
    "strategy_version_id",
    "engine_commit",
    "instrument_id",
    "timeframe",
    "snapshot_id",
    "snapshot_sha256",
    "calendar_version",
    "execution_model_version",
    "parameters_sha256",
    "trial_batch_id",
    "result_sha256",
    "status",
    "created_at_utc",
)

_UNLICENSED_DATA_TOKENS: Tuple[str, ...] = (
    "USER_IMPORTED",
    "LOCAL_CSV",
    "LOCAL_PARQUET_PRIVATE",
    "UNLICENSED",
)

_SEMVER_RE = re.compile(r"^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?")

_sync_schema_lock = threading.Lock()
_sync_tables_ready_engine_id: Optional[int] = None


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical_sha256(obj: Any) -> str:
    norm = _normalize_canonical_json_obj(obj, strip_volatile=False)
    encoded = json.dumps(norm, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _parse_semver(raw: str) -> Tuple[int, int, int]:
    m = _SEMVER_RE.match(str(raw or ""))
    if not m:
        return (0, 0, 0)
    return (
        int(m.group(1) or 0),
        int(m.group(2) or 0),
        int(m.group(3) or 0),
    )


def ensure_sync_tables(target_engine: Any = None) -> None:
    """Idempotently create sync protocol tables on the active SQLAlchemy engine."""
    global _sync_tables_ready_engine_id
    import database

    eng = target_engine or database.engine
    if target_engine is None and _sync_tables_ready_engine_id == id(eng):
        return
    with _sync_schema_lock:
        if target_engine is None and _sync_tables_ready_engine_id == id(eng):
            return
        database.Base.metadata.create_all(
            bind=eng,
            tables=[
                SyncObjectState.__table__,
                SyncChangeLog.__table__,
                SyncOperationLog.__table__,
                ExperimentSyncSubmission.__table__,
            ],
        )
        if target_engine is None:
            _sync_tables_ready_engine_id = id(eng)


def compute_handshake(
    *,
    client_version: Optional[str] = None,
    schema_version: str = "1.1",
    runtime_mode: Optional[str] = None,
    viewer_role: Optional[str] = None,
) -> Dict[str, Any]:
    """Negotiate protocol compatibility, object scopes, and graceful degradation features."""
    raw_client_version = settings.APP_VERSION if client_version is None else client_version
    client_v_clean = str(raw_client_version or "").strip() or "0.0.0"
    schema_v_clean = str(schema_version or "").strip()
    effective_mode = get_effective_runtime_mode()

    ver_ok = _parse_semver(client_v_clean) >= _parse_semver(MIN_CLIENT_VERSION)
    schema_ok = schema_v_clean == SYNC_SCHEMA_VERSION
    compatible = bool(ver_ok and schema_ok)

    degraded: List[str] = []
    if not ver_ok:
        degraded.extend(
            [
                "incremental_sync_push",
                "experiment_cloud_reverify",
                "client_upgrade_required",
            ]
        )
    if not schema_ok:
        degraded.extend(
            [
                "schema_delta_pull",
                "versioned_conflict_diff",
            ]
        )
    # Deduplicate preserving order
    degraded = list(dict.fromkeys(degraded))

    if effective_mode == "local_research":
        session_scope = "LOCAL_RESEARCH"
    elif (viewer_role or "").strip().lower() == "admin":
        session_scope = "CLOUD_ADMIN"
    else:
        session_scope = "CLOUD_AUTHENTICATED"

    return {
        "compatible": compatible,
        "min_client_version": MIN_CLIENT_VERSION,
        "server_version": SERVER_VERSION,
        "schema_version": SYNC_SCHEMA_VERSION,
        "client_version": client_v_clean,
        "client_runtime_mode": runtime_mode,
        "session_scope": session_scope,
        "allowed_sync_objects": list(ALLOWED_SYNC_OBJECTS),
        "readonly_cloud_objects": list(READONLY_CLOUD_OBJECTS),
        "degraded_features": degraded,
    }


def _parse_cursor(cursor: Optional[str]) -> int:
    raw = str(cursor or "").strip()
    if not raw:
        return 0
    if not raw.isdigit():
        raise QuantPilotHttpError(
            status_code=400,
            code="INVALID_CURSOR",
            detail="INVALID_CURSOR",
        )
    return int(raw)


def _parse_types_filter(types: Optional[str | Sequence[str]]) -> Optional[List[str]]:
    if types is None:
        return None
    if isinstance(types, str):
        parts = [p.strip().lower() for p in types.split(",") if p.strip()]
    else:
        parts = [str(p).strip().lower() for p in types if str(p).strip()]
    return parts or None


def pull_sync_deltas(
    *,
    cursor: Optional[str] = "",
    types: Optional[str | Sequence[str]] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Return ordered, cursor-paginated incremental deltas strictly after `cursor`."""
    import database

    ensure_sync_tables()
    start_seq = _parse_cursor(cursor)
    type_list = _parse_types_filter(types)
    bounded_limit = max(1, min(int(limit or 100), 500))

    db = database.SessionLocal()
    try:
        q = db.query(SyncChangeLog).filter(SyncChangeLog.seq > start_seq)
        if type_list:
            q = q.filter(SyncChangeLog.object_type.in_(type_list))
        rows = q.order_by(SyncChangeLog.seq.asc()).limit(bounded_limit + 1).all()

        has_more = len(rows) > bounded_limit
        page = rows[:bounded_limit]
        items: List[Dict[str, Any]] = []
        for row in page:
            try:
                parsed_payload = json.loads(row.payload_json)
            except Exception:
                parsed_payload = {}
            items.append(
                {
                    "seq": int(row.seq),
                    "operation_id": row.operation_id,
                    "object_type": row.object_type,
                    "object_id": row.object_id,
                    "version": int(row.version),
                    "payload": parsed_payload,
                    "payload_sha256": row.payload_sha256,
                    "updated_at_utc": row.created_at_utc,
                }
            )

        if page:
            next_cursor = str(page[-1].seq)
        else:
            next_cursor = str(start_seq)

        return {
            "next_cursor": next_cursor,
            "server_time_utc": _utc_iso_now(),
            "items": items,
            "has_more": has_more,
            "count": len(items),
        }
    finally:
        db.close()


def push_sync_object(
    *,
    operation_id: str,
    object_type: str,
    object_id: str,
    base_version: int,
    payload: Mapping[str, Any],
) -> Dict[str, Any]:
    """Apply an idempotent, optimistically-locked versioned sync push with 409 conflict diff & 403 formal guard."""
    import database

    op_id = str(operation_id or "").strip()
    obj_type = str(object_type or "").strip().lower()
    obj_id = str(object_id or "").strip()

    if not op_id or not obj_type or not obj_id:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_SYNC_PUSH",
            detail="operation_id, object_type, and object_id are required.",
        )

    # Hard boundary: NEVER allow client sync push to mutate cloud-authoritative formal objects
    if obj_type in FORBIDDEN_FORMAL_SYNC_OBJECTS:
        raise QuantPilotHttpError(
            status_code=403,
            code="FORMAL_OBJECT_SYNC_FORBIDDEN",
            detail="FORMAL_OBJECT_SYNC_FORBIDDEN",
            extra={"object_type": obj_type, "object_id": obj_id},
        )

    if obj_type not in ALLOWED_SYNC_OBJECTS_SET:
        raise QuantPilotHttpError(
            status_code=422,
            code="UNSUPPORTED_SYNC_OBJECT_TYPE",
            detail=f"Unsupported syncable object_type: {obj_type}",
            extra={"object_type": obj_type, "allowed_sync_objects": list(ALLOWED_SYNC_OBJECTS)},
        )

    if int(base_version) < 0:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_BASE_VERSION",
            detail="base_version must be >= 0",
        )

    ensure_sync_tables()
    clean_payload = _normalize_canonical_json_obj(dict(payload or {}), strip_volatile=False)
    payload_json = json.dumps(clean_payload, sort_keys=True, ensure_ascii=False)
    payload_sha = _canonical_sha256(clean_payload)

    db = database.SessionLocal()
    try:
        # 1. Idempotency check on operation_id
        prev_op = (
            db.query(SyncOperationLog)
            .filter(SyncOperationLog.operation_id == op_id)
            .first()
        )
        if prev_op is not None:
            if (
                prev_op.object_type == obj_type
                and prev_op.object_id == obj_id
                and prev_op.payload_sha256 == payload_sha
            ):
                saved = json.loads(prev_op.response_json)
                saved["idempotent_replay"] = True
                return saved
            raise QuantPilotHttpError(
                status_code=409,
                code="OPERATION_ID_CONFLICT",
                detail="OPERATION_ID_CONFLICT",
                extra={"operation_id": op_id},
            )

        # 2. Optimistic version check
        existing = (
            db.query(SyncObjectState)
            .filter(
                SyncObjectState.object_type == obj_type,
                SyncObjectState.object_id == obj_id,
            )
            .first()
        )
        cloud_version = int(existing.version) if existing is not None else 0
        cloud_draft = json.loads(existing.payload_json) if existing is not None else None

        if int(base_version) != cloud_version:
            raise QuantPilotHttpError(
                status_code=409,
                code="SYNC_VERSION_CONFLICT",
                detail="SYNC_VERSION_CONFLICT",
                extra={
                    "object_type": obj_type,
                    "object_id": obj_id,
                    "local_draft": clean_payload,
                    "cloud_draft": cloud_draft,
                    "cloud_version": cloud_version,
                    "base_version": int(base_version),
                },
            )

        now_iso = _utc_iso_now()
        new_version = cloud_version + 1

        if existing is None:
            state_row = SyncObjectState(
                object_type=obj_type,
                object_id=obj_id,
                version=new_version,
                payload_json=payload_json,
                payload_sha256=payload_sha,
                last_operation_id=op_id,
                updated_at_utc=now_iso,
            )
            db.add(state_row)
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                raced = (
                    db.query(SyncObjectState)
                    .filter(
                        SyncObjectState.object_type == obj_type,
                        SyncObjectState.object_id == obj_id,
                    )
                    .first()
                )
                raced_ver = int(raced.version) if raced is not None else 1
                raced_draft = json.loads(raced.payload_json) if raced is not None else None
                raise QuantPilotHttpError(
                    status_code=409,
                    code="SYNC_VERSION_CONFLICT",
                    detail="SYNC_VERSION_CONFLICT",
                    extra={
                        "object_type": obj_type,
                        "object_id": obj_id,
                        "local_draft": clean_payload,
                        "cloud_draft": raced_draft,
                        "cloud_version": raced_ver,
                        "base_version": int(base_version),
                    },
                )
        else:
            updated_rows = (
                db.query(SyncObjectState)
                .filter(
                    SyncObjectState.id == existing.id,
                    SyncObjectState.version == int(base_version),
                )
                .update(
                    {
                        SyncObjectState.version: new_version,
                        SyncObjectState.payload_json: payload_json,
                        SyncObjectState.payload_sha256: payload_sha,
                        SyncObjectState.last_operation_id: op_id,
                        SyncObjectState.updated_at_utc: now_iso,
                    },
                    synchronize_session=False,
                )
            )
            if updated_rows == 0:
                db.rollback()
                raced = (
                    db.query(SyncObjectState)
                    .filter(
                        SyncObjectState.object_type == obj_type,
                        SyncObjectState.object_id == obj_id,
                    )
                    .first()
                )
                raced_ver = int(raced.version) if raced is not None else cloud_version
                raced_draft = json.loads(raced.payload_json) if raced is not None else cloud_draft
                raise QuantPilotHttpError(
                    status_code=409,
                    code="SYNC_VERSION_CONFLICT",
                    detail="SYNC_VERSION_CONFLICT",
                    extra={
                        "object_type": obj_type,
                        "object_id": obj_id,
                        "local_draft": clean_payload,
                        "cloud_draft": raced_draft,
                        "cloud_version": raced_ver,
                        "base_version": int(base_version),
                    },
                )

        changelog = SyncChangeLog(
            operation_id=op_id,
            object_type=obj_type,
            object_id=obj_id,
            version=new_version,
            payload_json=payload_json,
            payload_sha256=payload_sha,
            created_at_utc=now_iso,
        )
        db.add(changelog)
        db.flush()

        response_payload = {
            "status": "APPLIED",
            "operation_id": op_id,
            "object_type": obj_type,
            "object_id": obj_id,
            "version": new_version,
            "cloud_version": new_version,
            "cursor": str(changelog.seq),
            "idempotent_replay": False,
            "payload": clean_payload,
            "payload_sha256": payload_sha,
            "updated_at_utc": now_iso,
        }

        op_log = SyncOperationLog(
            operation_id=op_id,
            object_type=obj_type,
            object_id=obj_id,
            base_version=int(base_version),
            resulting_version=new_version,
            cursor_seq=int(changelog.seq),
            payload_sha256=payload_sha,
            response_json=json.dumps(response_payload, sort_keys=True, ensure_ascii=False),
            created_at_utc=now_iso,
        )
        db.add(op_log)
        db.commit()
        return response_payload
    except QuantPilotHttpError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _validate_15_field_manifest(manifest: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(manifest, Mapping):
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_EXPERIMENT_MANIFEST",
            detail="ExperimentManifest must be a JSON object with all 15 canonical fields.",
        )
    missing: List[str] = []
    for field in REQUIRED_EXPERIMENT_MANIFEST_FIELDS:
        val = manifest.get(field)
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(field)
    if missing:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_EXPERIMENT_MANIFEST",
            detail=f"Missing required ExperimentManifest fields: {', '.join(missing)}",
            extra={"missing_fields": missing},
        )
    return _normalize_canonical_json_obj(dict(manifest), strip_volatile=False)


def _is_unlicensed_or_user_imported(
    manifest: Mapping[str, Any],
    strategy_spec: Mapping[str, Any],
) -> Optional[str]:
    candidates = [
        ("manifest.snapshot_id", str(manifest.get("snapshot_id") or "")),
        ("manifest.source_id", str(manifest.get("source_id") or "")),
        ("strategy_spec.source_id", str(strategy_spec.get("source_id") or "")),
        ("strategy_spec.snapshot_id", str(strategy_spec.get("snapshot_id") or "")),
    ]
    for field_name, raw_val in candidates:
        up = raw_val.strip().upper()
        if not up:
            continue
        for tok in _UNLICENSED_DATA_TOKENS:
            if tok in up:
                return f"{field_name}={raw_val}"
    return None


def _symbol_from_spec_or_manifest(
    strategy_spec: Mapping[str, Any],
    manifest: Mapping[str, Any],
) -> str:
    raw_sym = str(strategy_spec.get("symbol") or "").strip()
    if raw_sym:
        return raw_sym.upper()
    inst = str(manifest.get("instrument_id") or "").strip()
    if ":" in inst:
        return inst.split(":")[-1].strip().upper()
    return inst.upper()


def _submission_row_to_dict(row: ExperimentSyncSubmission) -> Dict[str, Any]:
    try:
        parity = json.loads(row.parity_report_json)
    except Exception:
        parity = {}
    return {
        "submission_id": row.submission_id,
        "experiment_id": row.experiment_id,
        "verification_status": row.verification_status,
        "manifest_sha256": row.manifest_sha256,
        "client_result_sha256": row.client_result_sha256,
        "cloud_result_sha256": row.cloud_result_sha256,
        "approved_live": False,
        "client_claims_ignored": True,
        "parity_report": parity,
        "created_at_utc": row.created_at_utc,
    }


def submit_experiment_for_reverification(
    *,
    manifest: Mapping[str, Any],
    strategy_spec: Mapping[str, Any],
    client_claimed_metrics: Optional[Mapping[str, Any]] = None,
    closed_bars_now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Validate 15-field ExperimentManifest, ignore client claims, and run independent cloud re-verification.

    ``closed_bars_only`` defaults to True (same contract as every other backtest entry) and
    the recompute bars go through ``backtest.closed_bars``; ``closed_bars_now_utc`` exists
    only so tests can pin the market clock.
    """
    from api.backtest import _resolve_benchmark_symbol, build_backtest_research_verdict
    from backtest.engine import BacktestEngine
    from backtest.execution_model import EXECUTION_MODEL_VERSION
    from data_gateway.gateway import gateway
    from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
    import database

    clean_manifest = _validate_15_field_manifest(manifest)
    clean_spec = _normalize_canonical_json_obj(dict(strategy_spec or {}), strip_volatile=False)
    clean_claimed = (
        _normalize_canonical_json_obj(dict(client_claimed_metrics), strip_volatile=False)
        if client_claimed_metrics is not None
        else None
    )

    manifest_sha = _canonical_sha256(clean_manifest)
    client_result_sha = str(clean_manifest["result_sha256"]).strip()
    submission_id = f"sub_{uuid.uuid4().hex[:16]}"
    now_iso = _utc_iso_now()

    ensure_sync_tables()

    # 1. Reject unlicensed / USER_IMPORTED local datasets as REJECTED_UNREPRODUCIBLE
    unlicensed_hit = _is_unlicensed_or_user_imported(clean_manifest, clean_spec)
    if unlicensed_hit is not None:
        parity_report: Dict[str, Any] = {
            "reproducible": False,
            "reason": "UNLICENSED_OR_USER_IMPORTED_DATA",
            "rejected_source": unlicensed_hit,
            "client_claims_ignored": True,
            "approved_live": False,
            "client_result_sha256": client_result_sha,
            "cloud_result_sha256": None,
        }
        return _persist_experiment_submission(
            submission_id=submission_id,
            manifest=clean_manifest,
            strategy_spec=clean_spec,
            client_claimed_metrics=clean_claimed,
            manifest_sha=manifest_sha,
            client_result_sha=client_result_sha,
            cloud_result_sha=None,
            verification_status="REJECTED_UNREPRODUCIBLE",
            parity_report=parity_report,
            created_at_utc=now_iso,
        )

    # 2. Independently fetch licensed market data & run authoritative cloud BacktestEngine
    raw_symbol = _symbol_from_spec_or_manifest(clean_spec, clean_manifest)
    if not raw_symbol:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_STRATEGY_SPEC",
            detail="Missing symbol in strategy_spec or instrument_id in manifest.",
        )
    try:
        symbol = resolve_symbol_identity(raw_symbol)["canonical"]
    except InvalidSymbolError as exc:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_SYMBOL",
            detail=str(exc),
        ) from exc

    strategy_id = str(clean_spec.get("strategy_id") or "ma_trend_cross").strip()
    params = dict(clean_spec.get("params") or {})
    initial_capital = float(clean_spec.get("initial_capital", 100000.0))
    period = str(clean_spec.get("period") or "1y").strip()
    interval = str(clean_spec.get("interval") or clean_manifest.get("timeframe") or "1d").strip().lower()
    commission = float(clean_spec.get("commission", 1.0))
    slippage = float(clean_spec.get("slippage_pct", 0.0005))
    stop_loss = float(clean_spec["stop_loss_pct"]) if clean_spec.get("stop_loss_pct") else None
    take_profit = float(clean_spec["take_profit_pct"]) if clean_spec.get("take_profit_pct") else None
    cooldown_bars = int(clean_spec.get("cooldown_bars") or 0)
    trailing_stop = float(clean_spec["trailing_stop_pct"]) if clean_spec.get("trailing_stop_pct") else None
    partial_tp = float(clean_spec["partial_tp_pct"]) if clean_spec.get("partial_tp_pct") else None
    partial_tp_ratio = float(clean_spec.get("partial_tp_ratio") or 0.5)
    closed_bars_only = bool(clean_spec.get("closed_bars_only", True))
    max_bar_volume_pct = float(clean_spec.get("max_bar_volume_pct") or 0.05)

    try:
        bars = gateway.get_historical_bars(symbol, period=period, interval=interval) or []
    except Exception as exc:
        bars = []
        logger.warning("Cloud re-verification failed to fetch licensed bars for %s: %s", symbol, type(exc).__name__)
    if closed_bars_only and bars:
        from backtest.closed_bars import select_closed_bars

        bars = select_closed_bars(
            bars, symbol=symbol, interval=interval, now_utc=closed_bars_now_utc
        )

    if not bars:
        parity_report = {
            "reproducible": False,
            "reason": "LICENSED_CLOUD_BARS_UNAVAILABLE",
            "symbol": symbol,
            "interval": interval,
            "period": period,
            "client_claims_ignored": True,
            "approved_live": False,
            "client_result_sha256": client_result_sha,
            "cloud_result_sha256": None,
        }
        return _persist_experiment_submission(
            submission_id=submission_id,
            manifest=clean_manifest,
            strategy_spec=clean_spec,
            client_claimed_metrics=clean_claimed,
            manifest_sha=manifest_sha,
            client_result_sha=client_result_sha,
            cloud_result_sha=None,
            verification_status="REJECTED_UNREPRODUCIBLE",
            parity_report=parity_report,
            created_at_utc=now_iso,
        )

    benchmark_symbol = _resolve_benchmark_symbol(symbol, clean_spec.get("benchmark_symbol"))
    benchmark_bars: List[Dict[str, Any]] = []
    benchmark_mode = "MARKET_INDEX"
    if symbol == benchmark_symbol:
        benchmark_bars = list(bars)
        benchmark_mode = "SELF_BUY_AND_HOLD"
    else:
        try:
            benchmark_bars = (
                gateway.get_historical_bars(
                    benchmark_symbol,
                    period=period,
                    interval="1d",
                    closed_only=False,
                )
                or []
            )
        except Exception:
            benchmark_bars = []
        if closed_bars_only and benchmark_bars:
            # S2-C: benchmark must use the same closed-bar contract as the strategy series.
            from data_gateway.closed_bars import select_closed_bars

            benchmark_bars = select_closed_bars(benchmark_bars, symbol=benchmark_symbol, interval="1d")

    res = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=bars,
        interval=interval,
        strategy_id=strategy_id,
        strategy_params=params,
        initial_capital=initial_capital,
        commission_per_trade=commission,
        slippage_pct=slippage,
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit,
        benchmark_bars=benchmark_bars,
        benchmark_symbol=benchmark_symbol if benchmark_bars else None,
        cooldown_bars=cooldown_bars,
        trailing_stop_pct=trailing_stop,
        partial_tp_pct=partial_tp,
        partial_tp_ratio=partial_tp_ratio,
        closed_bars_only=False,  # bars are already selected by `backtest.closed_bars` above
        max_bar_volume_pct=max_bar_volume_pct,
        n_trials=1,
    )

    if not res.get("success"):
        gate_err = res.get("gate_error") or {}
        parity_report = {
            "reproducible": False,
            "reason": "CLOUD_BACKTEST_GATE_FAILED",
            "gate_reason": gate_err.get("reason"),
            "symbol": symbol,
            "strategy_id": strategy_id,
            "client_claims_ignored": True,
            "approved_live": False,
            "client_result_sha256": client_result_sha,
            "cloud_result_sha256": None,
        }
        return _persist_experiment_submission(
            submission_id=submission_id,
            manifest=clean_manifest,
            strategy_spec=clean_spec,
            client_claimed_metrics=clean_claimed,
            manifest_sha=manifest_sha,
            client_result_sha=client_result_sha,
            cloud_result_sha=None,
            verification_status="REJECTED_UNREPRODUCIBLE",
            parity_report=parity_report,
            created_at_utc=now_iso,
        )

    verdict_obj = build_backtest_research_verdict(res.get("metrics"))
    res["benchmark_mode"] = benchmark_mode
    res["research_verdict"] = verdict_obj
    cloud_result_sha = compute_canonical_result_sha256("backtest", res)

    cloud_metrics = dict(res.get("metrics") or {})
    hash_matched = client_result_sha.lower() == cloud_result_sha.lower()

    # Detect tampered client_claimed_metrics or unauthorized approved_live claims
    claimed_metrics_drift: Dict[str, Any] = {}
    if isinstance(clean_claimed, Mapping):
        if clean_claimed.get("approved_live") is True:
            claimed_metrics_drift["approved_live"] = {
                "claimed": True,
                "cloud": False,
                "reason": "CLIENT_APPROVAL_CLAIMS_NEVER_TRUSTED",
            }
        for metric_key in ("sharpe_ratio", "total_return_pct", "max_drawdown_pct", "win_rate_pct", "trade_count"):
            if metric_key in clean_claimed and clean_claimed[metric_key] is not None:
                try:
                    c_val = float(clean_claimed[metric_key])
                    s_raw = cloud_metrics.get(metric_key)
                    s_val = float(s_raw) if s_raw is not None else 0.0
                    if not math.isfinite(c_val) or abs(c_val - s_val) > 1e-4:
                        claimed_metrics_drift[metric_key] = {
                            "claimed": clean_claimed[metric_key],
                            "cloud": s_raw,
                            "delta": round(abs(c_val - s_val), 6) if math.isfinite(c_val) else None,
                        }
                except (TypeError, ValueError):
                    claimed_metrics_drift[metric_key] = {
                        "claimed": clean_claimed[metric_key],
                        "cloud": cloud_metrics.get(metric_key),
                    }

    verification_status = (
        "REVERIFIED_MATCH"
        if (hash_matched and not claimed_metrics_drift)
        else "REVERIFIED_DRIFT"
    )

    parity_report = {
        "reproducible": True,
        "result_sha256_match": hash_matched,
        "client_result_sha256": client_result_sha,
        "cloud_result_sha256": cloud_result_sha,
        "client_claims_ignored": True,
        "approved_live": False,
        "claimed_metrics_drift": claimed_metrics_drift,
        "symbol": symbol,
        "strategy_id": strategy_id,
        "interval": interval,
        "period": period,
        "bar_count": len(bars),
        "trade_count": len(res.get("trades") or []),
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "cloud_metrics": {
            "total_return_pct": cloud_metrics.get("total_return_pct"),
            "sharpe_ratio": cloud_metrics.get("sharpe_ratio"),
            "max_drawdown_pct": cloud_metrics.get("max_drawdown_pct"),
            "win_rate_pct": cloud_metrics.get("win_rate_pct"),
            "trade_count": cloud_metrics.get("trade_count"),
        },
        "research_verdict": verdict_obj,
    }

    return _persist_experiment_submission(
        submission_id=submission_id,
        manifest=clean_manifest,
        strategy_spec=clean_spec,
        client_claimed_metrics=clean_claimed,
        manifest_sha=manifest_sha,
        client_result_sha=client_result_sha,
        cloud_result_sha=cloud_result_sha,
        verification_status=verification_status,
        parity_report=parity_report,
        created_at_utc=now_iso,
    )


def _persist_experiment_submission(
    *,
    submission_id: str,
    manifest: Mapping[str, Any],
    strategy_spec: Mapping[str, Any],
    client_claimed_metrics: Optional[Mapping[str, Any]],
    manifest_sha: str,
    client_result_sha: str,
    cloud_result_sha: Optional[str],
    verification_status: str,
    parity_report: Mapping[str, Any],
    created_at_utc: str,
) -> Dict[str, Any]:
    import database

    db = database.SessionLocal()
    try:
        row = ExperimentSyncSubmission(
            submission_id=submission_id,
            experiment_id=str(manifest["experiment_id"]),
            strategy_version_id=str(manifest["strategy_version_id"]),
            instrument_id=str(manifest["instrument_id"]),
            timeframe=str(manifest["timeframe"]),
            snapshot_id=str(manifest["snapshot_id"]),
            manifest_sha256=manifest_sha,
            client_result_sha256=client_result_sha,
            cloud_result_sha256=cloud_result_sha,
            verification_status=verification_status,
            approved_live=False,
            manifest_json=json.dumps(manifest, sort_keys=True, ensure_ascii=False),
            strategy_spec_json=json.dumps(strategy_spec, sort_keys=True, ensure_ascii=False),
            client_claimed_metrics_json=(
                json.dumps(client_claimed_metrics, sort_keys=True, ensure_ascii=False)
                if client_claimed_metrics is not None
                else None
            ),
            parity_report_json=json.dumps(parity_report, sort_keys=True, ensure_ascii=False),
            created_at_utc=created_at_utc,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _submission_row_to_dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def list_experiment_submissions(*, limit: int = 50) -> Dict[str, Any]:
    """List submitted experiment manifests and cloud re-verification verdicts newest-first."""
    import database

    ensure_sync_tables()
    bounded = max(1, min(int(limit or 50), 200))
    db = database.SessionLocal()
    try:
        rows = (
            db.query(ExperimentSyncSubmission)
            .order_by(ExperimentSyncSubmission.id.desc())
            .limit(bounded)
            .all()
        )
        items = [_submission_row_to_dict(r) for r in rows]
        return {"items": items, "count": len(items)}
    finally:
        db.close()


def get_experiment_submission(submission_id: str) -> Dict[str, Any]:
    """Retrieve a single cloud experiment re-verification record by submission_id."""
    import database

    ensure_sync_tables()
    db = database.SessionLocal()
    try:
        row = (
            db.query(ExperimentSyncSubmission)
            .filter(ExperimentSyncSubmission.submission_id == str(submission_id).strip())
            .first()
        )
        if row is None:
            raise QuantPilotHttpError(
                status_code=404,
                code="SUBMISSION_NOT_FOUND",
                detail="SUBMISSION_NOT_FOUND",
            )
        return _submission_row_to_dict(row)
    finally:
        db.close()
