"""Bounded asynchronous local research job runner with CAS cancellation & crash recovery (D05 / F04 / F12 / A18 / A44)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple
import uuid

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import sessionmaker

from models.local_job import LocalResearchJob
from security.local_auth import QuantPilotHttpError

logger = logging.getLogger(__name__)

PROCESS_RUN_ID = f"pid_{os.getpid()}_{uuid.uuid4().hex[:10]}"
MAX_JOB_WORKERS = min(2, max(1, (os.cpu_count() or 2)))

_VOLATILE_RESULT_KEYS = frozenset(
    {
        "completed_at",
        "requested_at",
        "as_of",
        "generated_at",
        "fetched_at_utc",
        "experiment_trial",
        "trial_uid",
        "experiment_uid",
        "saved_experiment_id",
        "trial_governance",
        "price_as_of",
        "updated_at",
    }
)
_PATH_REDACT_RE = re.compile(r"(?:/home/|/Users/|/tmp/|/var/|[A-Za-z]:\\)[^\s\"']+")


class _JobCancelledException(Exception):
    """Internal cooperative cancellation signal."""


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _normalize_canonical_json_obj(obj: Any, *, strip_volatile: bool = False) -> Any:
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return None
        rounded = round(obj, 8)
        return 0.0 if rounded == 0.0 else rounded
    if hasattr(obj, "item") and callable(obj.item) and type(obj).__module__.startswith("numpy"):
        return _normalize_canonical_json_obj(obj.item(), strip_volatile=strip_volatile)
    if hasattr(obj, "tolist") and callable(obj.tolist) and type(obj).__module__.startswith("numpy"):
        return _normalize_canonical_json_obj(obj.tolist(), strip_volatile=strip_volatile)
    if isinstance(obj, Mapping):
        out: Dict[str, Any] = {}
        for k in sorted(obj.keys(), key=str):
            ks = str(k)
            if strip_volatile and ks in _VOLATILE_RESULT_KEYS:
                continue
            out[ks] = _normalize_canonical_json_obj(obj[k], strip_volatile=strip_volatile)
        return out
    if isinstance(obj, (list, tuple)):
        return [_normalize_canonical_json_obj(v, strip_volatile=strip_volatile) for v in obj]
    return str(obj)


def compute_frozen_input_sha256(job_type: str, payload: Mapping[str, Any]) -> str:
    canonical_doc = {
        "job_type": str(job_type).strip(),
        "payload": _normalize_canonical_json_obj(dict(payload or {}), strip_volatile=False),
    }
    encoded = json.dumps(canonical_doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def compute_canonical_result_sha256(job_type: str, result: Mapping[str, Any]) -> str:
    canonical_doc = {
        "job_type": str(job_type).strip(),
        "result": _normalize_canonical_json_obj(dict(result or {}), strip_volatile=True),
    }
    encoded = json.dumps(canonical_doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _sanitize_error_message(exc: BaseException) -> Tuple[str, str]:
    if isinstance(exc, QuantPilotHttpError):
        msg = str(exc.detail or exc.code or "Job execution failed")
        code = str(exc.code or "JOB_EXECUTION_FAILED")
    else:
        raw_msg = str(exc) or type(exc).__name__
        msg = raw_msg.splitlines()[0].strip() if raw_msg else "Job execution failed"
        code = "INVALID_PARAMETER" if isinstance(exc, ValueError) else "JOB_EXECUTION_FAILED"
    msg = _PATH_REDACT_RE.sub("<redacted-path>", msg)
    if "Traceback" in msg:
        msg = "Job execution failed due to internal error."
    return code[:64], (msg[:480] or "Job execution failed")


def _parse_sweep_grid_axes(
    strategy_id: str,
    payload: Mapping[str, Any],
) -> Tuple[str, List[float], str, List[float]]:
    from backtest.robustness import DEFAULT_STRATEGY_GRIDS

    preset = DEFAULT_STRATEGY_GRIDS.get(strategy_id, DEFAULT_STRATEGY_GRIDS["ma_trend_cross"])
    param_grid = payload.get("param_grid")
    if isinstance(param_grid, Mapping) and len(param_grid) >= 2:
        grid_items = [(str(k).strip(), list(v)) for k, v in param_grid.items() if isinstance(v, (list, tuple))]
        if len(grid_items) >= 2:
            xp, xv_raw = grid_items[0]
            yp, yv_raw = grid_items[1]
            return xp, [float(x) for x in xv_raw], yp, [float(y) for y in yv_raw]

    xp = str(payload.get("x_param") or preset["x_param"]).strip()
    yp = str(payload.get("y_param") or preset["y_param"]).strip()
    xv_src = payload.get("x_values") if payload.get("x_values") is not None else preset["x_values"]
    yv_src = payload.get("y_values") if payload.get("y_values") is not None else preset["y_values"]
    return xp, [float(x) for x in xv_src], yp, [float(y) for y in yv_src]


@dataclass
class _ActiveJobHandle:
    job_id: str
    job_type: str
    payload: Dict[str, Any]
    cancel_event: threading.Event
    session_factory: Any
    parquet_root: Path


class LocalJobManager:
    """Thread-safe bounded job queue and state-machine coordinator for local research workloads."""

    def __init__(self, max_workers: int = MAX_JOB_WORKERS) -> None:
        self._max_workers = max(1, min(int(max_workers), 2))
        self._lock = threading.RLock()
        self._executor: Optional[ThreadPoolExecutor] = None
        self._active_handles: Dict[str, _ActiveJobHandle] = {}

    def _ensure_executor(self) -> ThreadPoolExecutor:
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers,
                    thread_name_prefix="qp-local-job",
                )
            return self._executor

    def active_job_ids(self) -> Set[str]:
        with self._lock:
            return set(self._active_handles.keys())

    @staticmethod
    def _open_current_session():
        import database

        database.ensure_local_job_tables()
        LocalResearchJob.__table__.create(bind=database.engine, checkfirst=True)
        return database.SessionLocal(), database.engine

    @staticmethod
    def _row_to_dict(row: LocalResearchJob, *, include_result: bool = True) -> Dict[str, Any]:
        result_obj: Optional[Dict[str, Any]] = None
        if include_result and row.result_json and row.status == "SUCCEEDED":
            try:
                result_obj = json.loads(row.result_json)
            except Exception:
                result_obj = None

        return {
            "job_id": row.job_id,
            "job_type": row.job_type,
            "status": row.status,
            "stage": row.stage,
            "progress_done": int(row.progress_done),
            "progress_total": int(row.progress_total),
            "frozen_input_sha256": row.frozen_input_sha256,
            "created_at_utc": row.created_at_utc,
            "idempotency_key": row.idempotency_key,
            "validation_verdict": row.validation_verdict,
            "started_at_utc": row.started_at_utc,
            "finished_at_utc": row.finished_at_utc,
            "cancelled_at_utc": row.cancelled_at_utc,
            "result": result_obj,
            "result_sha256": row.result_sha256 if row.status == "SUCCEEDED" else None,
            "error_code": row.error_code,
            "error_message": row.error_message,
        }

    def _estimate_initial_total(self, job_type: str, payload: Mapping[str, Any]) -> int:
        if job_type == "backtest":
            return 3
        if job_type == "parameter_sweep":
            strat_id = str(payload.get("strategy_id") or "ma_trend_cross").strip()
            try:
                _, xv, _, yv = _parse_sweep_grid_axes(strat_id, payload)
                return max(1, len(xv) * len(yv))
            except Exception:
                return 9
        if job_type == "screener_scan":
            custom = payload.get("custom_symbols") or payload.get("symbols")
            if isinstance(custom, list) and custom:
                return max(1, len(custom))
            try:
                from api.screener import _resolve_target_universe

                syms, _, _ = _resolve_target_universe(dict(payload))
                return max(1, len(syms))
            except Exception:
                return 1
        if job_type == "ml_evaluate":
            syms = payload.get("symbols")
            if isinstance(syms, list) and syms:
                return max(2, len(syms) + 1)
            return 2
        if job_type == "portfolio_backtest":
            return 3
        if job_type == "strategy_evolution":
            trials = max(2, min(int(payload.get("max_trials") or 16), 48))
            return trials + 4
        return 1

    def submit_job(
        self,
        *,
        job_type: str,
        payload: Mapping[str, Any],
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        from storage.local_market_store import local_market_store

        clean_payload = _normalize_canonical_json_obj(dict(payload or {}), strip_volatile=False)
        idem_key = (idempotency_key or "").strip() or None
        frozen_sha = compute_frozen_input_sha256(job_type, clean_payload)
        init_total = self._estimate_initial_total(job_type, clean_payload)

        db, bound_engine = self._open_current_session()
        try:
            if idem_key is not None:
                existing = (
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.idempotency_key == idem_key)
                    .first()
                )
                if existing is not None:
                    if existing.frozen_input_sha256 != frozen_sha:
                        raise QuantPilotHttpError(
                            status_code=409,
                            code="IDEMPOTENCY_KEY_CONFLICT",
                            detail="IDEMPOTENCY_KEY_CONFLICT",
                        )
                    return self._row_to_dict(existing, include_result=False)

            job_id = f"job_{uuid.uuid4().hex[:16]}"
            now_iso = _utc_iso_now()
            rec = LocalResearchJob(
                job_id=job_id,
                job_type=job_type,
                status="QUEUED",
                stage="QUEUED",
                progress_done=0,
                progress_total=init_total,
                idempotency_key=idem_key,
                payload_json=json.dumps(clean_payload, ensure_ascii=False),
                frozen_input_sha256=frozen_sha,
                worker_run_id=PROCESS_RUN_ID,
                created_at_utc=now_iso,
            )
            db.add(rec)
            db.commit()
            db.refresh(rec)
            submitted_view = self._row_to_dict(rec, include_result=False)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        bound_factory = sessionmaker(autocommit=False, autoflush=False, bind=bound_engine)
        bound_parquet_root = local_market_store.resolve_parquet_root()
        handle = _ActiveJobHandle(
            job_id=job_id,
            job_type=job_type,
            payload=clean_payload,
            cancel_event=threading.Event(),
            session_factory=bound_factory,
            parquet_root=bound_parquet_root,
        )
        with self._lock:
            self._active_handles[job_id] = handle
        self._ensure_executor().submit(self._run_job_worker, handle)
        return submitted_view

    def get_job(self, job_id: str) -> Dict[str, Any]:
        db, _ = self._open_current_session()
        try:
            row = db.query(LocalResearchJob).filter(LocalResearchJob.job_id == job_id).first()
            if row is None:
                raise QuantPilotHttpError(
                    status_code=404,
                    code="JOB_NOT_FOUND",
                    detail="JOB_NOT_FOUND",
                )
            return self._row_to_dict(row, include_result=True)
        finally:
            db.close()

    def list_jobs(
        self,
        *,
        status: Optional[str] = None,
        job_type: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        db, _ = self._open_current_session()
        try:
            q = db.query(LocalResearchJob)
            if status and status.strip():
                q = q.filter(LocalResearchJob.status == status.strip().upper())
            if job_type and job_type.strip():
                q = q.filter(LocalResearchJob.job_type == job_type.strip())
            total = int(q.count())
            rows = (
                q.order_by(LocalResearchJob.id.desc())
                .limit(max(1, min(int(limit), 200)))
                .all()
            )
            items = [self._row_to_dict(r, include_result=True) for r in rows]
            return {"items": items, "total": total, "count": len(items)}
        finally:
            db.close()

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            handle = self._active_handles.get(job_id)
            if handle is not None:
                handle.cancel_event.set()

        db, _ = self._open_current_session()
        try:
            row = db.query(LocalResearchJob).filter(LocalResearchJob.job_id == job_id).first()
            if row is None:
                raise QuantPilotHttpError(
                    status_code=404,
                    code="JOB_NOT_FOUND",
                    detail="JOB_NOT_FOUND",
                )
            if row.status == "CANCELLED":
                return {
                    "job_id": job_id,
                    "status": "CANCELLED",
                    "cancelled_at_utc": row.cancelled_at_utc or _utc_iso_now(),
                }
            if row.status in ("SUCCEEDED", "FAILED"):
                raise QuantPilotHttpError(
                    status_code=409,
                    code="JOB_ALREADY_TERMINAL",
                    detail="JOB_ALREADY_TERMINAL",
                )

            now_iso = _utc_iso_now()
            updated = (
                db.query(LocalResearchJob)
                .filter(
                    LocalResearchJob.job_id == job_id,
                    LocalResearchJob.status.in_(("QUEUED", "RUNNING")),
                )
                .update(
                    {
                        LocalResearchJob.status: "CANCELLED",
                        LocalResearchJob.stage: "CANCELLED",
                        LocalResearchJob.cancelled_at_utc: now_iso,
                        LocalResearchJob.finished_at_utc: now_iso,
                        LocalResearchJob.result_json: None,
                        LocalResearchJob.result_sha256: None,
                    },
                    synchronize_session=False,
                )
            )
            db.commit()
            if updated == 0:
                refreshed = db.query(LocalResearchJob).filter(LocalResearchJob.job_id == job_id).first()
                if refreshed and refreshed.status == "CANCELLED":
                    return {
                        "job_id": job_id,
                        "status": "CANCELLED",
                        "cancelled_at_utc": refreshed.cancelled_at_utc or now_iso,
                    }
                raise QuantPilotHttpError(
                    status_code=409,
                    code="JOB_ALREADY_TERMINAL",
                    detail="JOB_ALREADY_TERMINAL",
                )
            return {
                "job_id": job_id,
                "status": "CANCELLED",
                "cancelled_at_utc": now_iso,
            }
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _update_running_progress(
        handle: _ActiveJobHandle,
        *,
        stage: str,
        progress_done: int,
        progress_total: int,
    ) -> bool:
        if handle.cancel_event.is_set():
            raise _JobCancelledException()
        db = handle.session_factory()
        try:
            updated = (
                db.query(LocalResearchJob)
                .filter(
                    LocalResearchJob.job_id == handle.job_id,
                    LocalResearchJob.status == "RUNNING",
                )
                .update(
                    {
                        LocalResearchJob.stage: stage,
                        LocalResearchJob.progress_done: int(progress_done),
                        LocalResearchJob.progress_total: max(1, int(progress_total)),
                    },
                    synchronize_session=False,
                )
            )
            db.commit()
            if updated == 0:
                handle.cancel_event.set()
                raise _JobCancelledException()
            return True
        except _JobCancelledException:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            return False
        finally:
            db.close()

    def _load_bars_for_job(
        self,
        handle: _ActiveJobHandle,
        *,
        symbol: str,
        period: str = "1y",
        interval: str = "1d",
        source_id: Optional[str] = None,
        adjustment: str = "raw",
        closed_bars_only: bool = False,
    ) -> List[Dict[str, Any]]:
        from data_gateway.gateway import gateway
        from storage.local_market_store import LocalMarketStore

        store = LocalMarketStore(explicit_root=handle.parquet_root)
        if source_id:
            snap = store.query_snapshot(
                symbol,
                interval=interval,
                adjustment=adjustment,
                source_id=source_id,
                include_user_imported=True,
            )
            bars = list(snap["bars"]) if snap and snap.get("bars") else []
            if closed_bars_only and bars:
                bars = [
                    b
                    for b in bars
                    if bool(
                        b.get("closed")
                        if ("closed" in b and b["closed"] is not None)
                        else b.get("is_closed", True)
                    )
                ]
            return bars

        try:
            bars = gateway.get_historical_bars(
                symbol,
                period=period,
                interval=interval,
                closed_only=closed_bars_only,
            )
        except Exception:
            bars = []

        if not bars:
            snap_fb = store.query_snapshot(
                symbol,
                interval=interval,
                adjustment=None,
                include_user_imported=False,
            )
            if snap_fb and snap_fb.get("bars"):
                bars = [
                    {
                        "date": str(b.get("date") or b.get("session_date") or ""),
                        "open": float(b["open"]),
                        "high": float(b["high"]),
                        "low": float(b["low"]),
                        "close": float(b["close"]),
                        "volume": float(b["volume"]),
                        "closed": bool(b.get("closed", True)),
                    }
                    for b in snap_fb["bars"]
                    if (not closed_bars_only) or bool(b.get("closed", True))
                ]
        return bars

    def _execute_backtest_job(self, handle: _ActiveJobHandle) -> Tuple[Dict[str, Any], str, int]:
        from api.backtest import _resolve_benchmark_symbol, build_backtest_research_verdict
        from backtest.engine import BacktestEngine
        from data_gateway.symbols import resolve_symbol_identity

        payload = handle.payload
        raw_symbol = str(payload.get("symbol") or "").upper().strip()
        if not raw_symbol:
            raise ValueError("Missing symbol in backtest payload")
        symbol = resolve_symbol_identity(raw_symbol)["canonical"]

        strategy_id = str(payload.get("strategy_id") or "3d_multi_factor").strip()
        params = dict(payload.get("params") or {})
        initial_capital = float(payload.get("initial_capital", 100000.0))
        period = str(payload.get("period") or "1y").strip()
        interval = str(payload.get("interval") or "1d").strip().lower()
        commission = float(payload.get("commission", 1.0))
        slippage = float(payload.get("slippage_pct", 0.0005))
        stop_loss = float(payload["stop_loss_pct"]) if payload.get("stop_loss_pct") else None
        take_profit = float(payload["take_profit_pct"]) if payload.get("take_profit_pct") else None
        cooldown_bars = int(payload.get("cooldown_bars") or 0)
        trailing_stop = float(payload["trailing_stop_pct"]) if payload.get("trailing_stop_pct") else None
        partial_tp = float(payload["partial_tp_pct"]) if payload.get("partial_tp_pct") else None
        partial_tp_ratio = float(payload.get("partial_tp_ratio") or 0.5)
        closed_bars_only = bool(payload.get("closed_bars_only", False))
        source_id = str(payload.get("source_id") or "").strip() or None
        adjustment = str(payload.get("adjustment") or "raw").strip()

        if initial_capital <= 0:
            raise ValueError("initial_capital must be > 0")

        self._update_running_progress(handle, stage="PREPARING_DATA", progress_done=1, progress_total=3)
        if handle.cancel_event.wait(0.01):
            raise _JobCancelledException()

        bars = self._load_bars_for_job(
            handle,
            symbol=symbol,
            period=period,
            interval=interval,
            source_id=source_id,
            adjustment=adjustment,
            closed_bars_only=closed_bars_only,
        )
        if not bars:
            raise RuntimeError(f"Historical bars unavailable for {symbol}")

        benchmark_symbol = _resolve_benchmark_symbol(symbol, payload.get("benchmark_symbol"))
        benchmark_bars: List[Dict[str, Any]] = []
        benchmark_mode = "MARKET_INDEX"
        if symbol == benchmark_symbol:
            benchmark_bars = list(bars)
            benchmark_mode = "SELF_BUY_AND_HOLD"
        else:
            benchmark_bars = self._load_bars_for_job(
                handle,
                symbol=benchmark_symbol,
                period=period,
                interval="1d",
                source_id=None,
                closed_bars_only=False,
            )

        self._update_running_progress(handle, stage="SIMULATING_EXECUTION", progress_done=2, progress_total=3)
        if handle.cancel_event.is_set():
            raise _JobCancelledException()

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
            closed_bars_only=closed_bars_only,
            n_trials=1,
        )
        if not res.get("success"):
            gate = res.get("gate_error") or {}
            raise ValueError(str(gate.get("reason") or "Backtest gate check failed"))

        verdict_obj = build_backtest_research_verdict(res.get("metrics"))
        res["benchmark_mode"] = benchmark_mode
        res["research_verdict"] = verdict_obj
        return res, str(verdict_obj["code"]), 3

    def _execute_parameter_sweep_job(self, handle: _ActiveJobHandle) -> Tuple[Dict[str, Any], str, int]:
        from backtest.robustness import run_2d_param_heatmap
        from data_gateway.symbols import resolve_symbol_identity

        payload = handle.payload
        raw_symbol = str(payload.get("symbol") or "").upper().strip()
        if not raw_symbol:
            raise ValueError("Missing symbol in parameter_sweep payload")
        symbol = resolve_symbol_identity(raw_symbol)["canonical"]
        strategy_id = str(payload.get("strategy_id") or "ma_trend_cross").strip()
        period = str(payload.get("period") or "2y").strip()
        interval = str(payload.get("interval") or "1d").strip().lower()
        source_id = str(payload.get("source_id") or "").strip() or None
        adjustment = str(payload.get("adjustment") or "raw").strip()
        initial_capital = float(payload.get("initial_capital", 100000.0))
        commission = float(payload.get("commission", 1.0))
        slippage = float(payload.get("slippage_pct", 0.0005))
        stop_loss = float(payload["stop_loss_pct"]) if payload.get("stop_loss_pct") is not None else 0.06
        take_profit = float(payload["take_profit_pct"]) if payload.get("take_profit_pct") is not None else 0.15
        cooldown_bars = int(payload.get("cooldown_bars") or 0)

        xp, xv, yp, yv = _parse_sweep_grid_axes(strategy_id, payload)
        total_cells = max(1, len(xv) * len(yv))
        self._update_running_progress(handle, stage="PREPARING_DATA", progress_done=0, progress_total=total_cells)
        if handle.cancel_event.wait(0.015):
            raise _JobCancelledException()

        bars = self._load_bars_for_job(
            handle,
            symbol=symbol,
            period=period,
            interval=interval,
            source_id=source_id,
            adjustment=adjustment,
        )
        if len(bars) < 35:
            raise RuntimeError(f"Insufficient historical bars ({len(bars)} < 35) for {symbol}")

        def _check_cancelled() -> bool:
            return handle.cancel_event.wait(0.015)

        def _on_cell(done: int, total: int) -> None:
            self._update_running_progress(
                handle,
                stage="SWEEPING_GRID",
                progress_done=done,
                progress_total=total,
            )

        try:
            res = run_2d_param_heatmap(
                symbol=symbol,
                bars=bars,
                strategy_id=strategy_id,
                base_params=dict(payload.get("base_params") or payload.get("params") or {}),
                x_param=xp,
                x_values=xv,
                y_param=yp,
                y_values=yv,
                initial_capital=initial_capital,
                commission_per_trade=commission,
                slippage_pct=slippage,
                stop_loss_pct=stop_loss,
                take_profit_pct=take_profit,
                cooldown_bars=cooldown_bars,
                cancel_check=_check_cancelled,
                on_cell_complete=_on_cell,
            )
        except RuntimeError as exc:
            if str(exc) == "JOB_CANCELLED" or handle.cancel_event.is_set():
                raise _JobCancelledException() from exc
            raise

        verdict = str(res.get("verdict") or "RESEARCH_ONLY")
        return res, verdict, total_cells

    def _execute_screener_scan_job(self, handle: _ActiveJobHandle) -> Tuple[Dict[str, Any], str, int]:
        from api.screener import _build_primary_driver_zh, _resolve_target_universe
        from data_gateway.gateway import gateway
        from data_gateway.symbols import resolve_symbol_identity
        from scoring.fusion import ScoreFusionEngine

        filters = dict(handle.payload or {})
        target_symbols, pool_id, pool_label = _resolve_target_universe(filters)
        total_syms = max(1, len(target_symbols))
        self._update_running_progress(handle, stage="SCANNING_UNIVERSE", progress_done=0, progress_total=total_syms)

        min_inv = float(filters["min_investment_score"]) if filters.get("min_investment_score") is not None else None
        min_tim = float(filters["min_timing_score"]) if filters.get("min_timing_score") is not None else None
        max_risk = float(filters["max_risk_score"]) if filters.get("max_risk_score") is not None else None
        min_comp = float(filters["min_composite_score"]) if filters.get("min_composite_score") is not None else None
        max_pe = float(filters["max_pe"]) if filters.get("max_pe") is not None else None

        all_items: List[Dict[str, Any]] = []
        matched_items: List[Dict[str, Any]] = []
        errors: List[Dict[str, str]] = []

        for idx, sym in enumerate(target_symbols, start=1):
            if handle.cancel_event.wait(0.01):
                raise _JobCancelledException()
            try:
                ident = resolve_symbol_identity(sym)
                canon = ident["canonical"]
                quote = gateway.get_quote(canon)
                price = quote.get("price")
                if not isinstance(price, (int, float)) or float(price) <= 0:
                    bars_fb = self._load_bars_for_job(handle, symbol=canon, period="1y", interval="1d")
                    if bars_fb:
                        price = float(bars_fb[-1]["close"])
                        quote = {
                            **quote,
                            "price": price,
                            "quality_status": quote.get("quality_status") or "STALE",
                        }
                if not isinstance(price, (int, float)) or float(price) <= 0:
                    errors.append({"symbol": canon, "reason": "QUOTE_UNAVAILABLE"})
                else:
                    scores = ScoreFusionEngine.evaluate_symbol(
                        canon, save_to_db=False, _prefetched={"quote": quote}
                    )
                    inv_s = float(scores["investment_score"])
                    tim_s = float(scores["timing_score"])
                    rsk_s = float(scores["risk_score"])
                    comp_s = float(scores["composite_score"])
                    is_crypto = ident["market"] == "crypto"
                    fund_sum = scores.get("fundamentals_summary") or {}
                    pe_val = None if is_crypto else (fund_sum.get("pe_ttm") or quote.get("pe_ratio"))
                    inv_status = ((scores.get("provenance") or {}).get("investment") or {}).get("status")
                    item = {
                        "symbol": canon,
                        "name": quote.get("name") or scores.get("name") or canon,
                        "market": ident["market"],
                        "currency": quote.get("currency") or ident["currency"],
                        "price": round(float(price), 4),
                        "pe_ratio": round(float(pe_val), 2) if isinstance(pe_val, (int, float)) else None,
                        "investment_score": inv_s,
                        "timing_score": tim_s,
                        "risk_score": rsk_s,
                        "composite_score": comp_s,
                        "primary_driver_zh": _build_primary_driver_zh(
                            inv_s, tim_s, rsk_s, comp_s, is_crypto, inv_status
                        ),
                    }
                    all_items.append(item)
                    passes = (
                        (min_inv is None or inv_s >= min_inv)
                        and (min_tim is None or tim_s >= min_tim)
                        and (max_risk is None or rsk_s <= max_risk)
                        and (min_comp is None or comp_s >= min_comp)
                        and (max_pe is None or (item["pe_ratio"] is not None and item["pe_ratio"] <= max_pe))
                    )
                    if passes:
                        matched_items.append(item)
            except Exception as exc:
                errors.append({"symbol": sym, "reason": _sanitize_error_message(exc)[1]})

            self._update_running_progress(
                handle,
                stage="SCANNING_UNIVERSE",
                progress_done=idx,
                progress_total=total_syms,
            )

        matched_items.sort(key=lambda r: float(r.get("composite_score") or 0.0), reverse=True)
        all_items.sort(key=lambda r: float(r.get("composite_score") or 0.0), reverse=True)
        verdict = (
            "INSUFFICIENT_EVIDENCE"
            if not all_items
            else ("RESEARCH_ONLY" if not matched_items else "CONTINUE_RESEARCH")
        )
        res_out = {
            "status": "PARTIAL" if errors else "OK",
            "pool": {"id": pool_id, "label_zh": pool_label, "total_symbols": len(target_symbols)},
            "total_scanned": len(target_symbols),
            "evaluated_count": len(all_items),
            "failed_count": len(errors),
            "matches_count": len(matched_items),
            "items": matched_items,
            "all_items": all_items,
            "errors": errors,
        }
        return res_out, verdict, total_syms

    def _execute_ml_evaluate_job(self, handle: _ActiveJobHandle) -> Tuple[Dict[str, Any], str, int]:
        from data_gateway.symbols import resolve_symbol_identity
        from ml.predictor_5y import (
            get_symbol_prediction_and_projection,
            train_and_build_radar_from_bars,
        )

        payload = handle.payload
        symbols_raw = payload.get("symbols")
        if isinstance(symbols_raw, list) and symbols_raw:
            syms = [resolve_symbol_identity(str(s))["canonical"] for s in symbols_raw if str(s).strip()]
            total_steps = max(2, len(syms) + 1)
            bars_map: Dict[str, List[Dict[str, Any]]] = {}
            for idx, sym in enumerate(syms, start=1):
                if handle.cancel_event.wait(0.01):
                    raise _JobCancelledException()
                bars_map[sym] = self._load_bars_for_job(handle, symbol=sym, period="3y", interval="1d")
                self._update_running_progress(
                    handle, stage="PREPARING_DATA", progress_done=idx, progress_total=total_steps
                )
            radar = train_and_build_radar_from_bars(
                bars_map,
                horizon=int(payload.get("horizon") or 10),
                persist=False,
            )
            verdict = str((radar.get("quality_gate") or {}).get("status") or "RESEARCH_ONLY")
            return radar, verdict, total_steps

        raw_sym = str(payload.get("symbol") or "NVDA").strip()
        canon = resolve_symbol_identity(raw_sym)["canonical"]
        self._update_running_progress(handle, stage="EVALUATING_MODEL", progress_done=1, progress_total=2)
        if handle.cancel_event.wait(0.01):
            raise _JobCancelledException()

        res = get_symbol_prediction_and_projection(
            canon,
            reanchor_live=bool(payload.get("reanchor_live", False)),
        )
        verdict = str(
            (res.get("quality_gate") or {}).get("status")
            or res.get("model_status")
            or "RESEARCH_ONLY"
        )
        return res, verdict, 2

    def _execute_portfolio_backtest_job(
        self, handle: _ActiveJobHandle
    ) -> Tuple[Dict[str, Any], Optional[str], int]:
        from engine.portfolio_runner import execute_portfolio_backtest_request

        payload = dict(handle.payload or {})
        self._update_running_progress(handle, stage="PREPARING_PORTFOLIO", progress_done=0, progress_total=3)

        def _prog(done: int, total: int, stage: str) -> None:
            self._update_running_progress(
                handle,
                stage=stage,
                progress_done=max(0, int(done)),
                progress_total=max(1, int(total)),
            )

        try:
            res = execute_portfolio_backtest_request(
                payload,
                max_symbols_cap=120,
                progress_cb=_prog,
                cancel_check=lambda: handle.cancel_event.is_set(),
            )
        except InterruptedError as exc:
            raise _JobCancelledException() from exc

        metrics = res.get("metrics") or {}
        sharpe = float(metrics.get("sharpe_ratio") or 0.0)
        ret = float(metrics.get("total_return_pct") or 0.0)
        verdict = "PASS" if (ret > 0 and sharpe >= 0.4) else ("WARN" if ret > -10 else "REJECT")
        return res, verdict, 3

    def _execute_strategy_evolution_job(
        self, handle: _ActiveJobHandle
    ) -> Tuple[Dict[str, Any], Optional[str], int]:
        from engine.portfolio_runner import execute_evolution_request

        payload = dict(handle.payload or {})
        est_total = max(6, min(int(payload.get("max_trials") or 16), 48) + 4)
        self._update_running_progress(handle, stage="PREPARING_EVOLUTION", progress_done=0, progress_total=est_total)
        last_total = [est_total]

        def _prog(done: int, total: int, stage: str) -> None:
            last_total[0] = max(1, int(total))
            self._update_running_progress(
                handle,
                stage=stage,
                progress_done=max(0, int(done)),
                progress_total=last_total[0],
            )

        try:
            res = execute_evolution_request(
                payload,
                max_symbols_cap=80,
                max_trials_cap=48,
                progress_cb=_prog,
                cancel_check=lambda: handle.cancel_event.is_set(),
            )
        except InterruptedError as exc:
            raise _JobCancelledException() from exc

        verdict = str(res.get("verdict") or "WARN")
        return res, verdict, last_total[0]

    def _run_job_worker(self, handle: _ActiveJobHandle) -> None:
        try:
            if handle.cancel_event.is_set():
                return

            # Atomic CAS transition QUEUED -> RUNNING
            db = handle.session_factory()
            try:
                started_iso = _utc_iso_now()
                promoted = (
                    db.query(LocalResearchJob)
                    .filter(
                        LocalResearchJob.job_id == handle.job_id,
                        LocalResearchJob.status == "QUEUED",
                    )
                    .update(
                        {
                            LocalResearchJob.status: "RUNNING",
                            LocalResearchJob.stage: "STARTING",
                            LocalResearchJob.started_at_utc: started_iso,
                        },
                        synchronize_session=False,
                    )
                )
                db.commit()
                if promoted == 0:
                    return
            except Exception:
                db.rollback()
                return
            finally:
                db.close()

            if handle.job_type == "backtest":
                result_obj, verdict, final_total = self._execute_backtest_job(handle)
            elif handle.job_type == "parameter_sweep":
                result_obj, verdict, final_total = self._execute_parameter_sweep_job(handle)
            elif handle.job_type == "screener_scan":
                result_obj, verdict, final_total = self._execute_screener_scan_job(handle)
            elif handle.job_type == "ml_evaluate":
                result_obj, verdict, final_total = self._execute_ml_evaluate_job(handle)
            elif handle.job_type == "portfolio_backtest":
                result_obj, verdict, final_total = self._execute_portfolio_backtest_job(handle)
            elif handle.job_type == "strategy_evolution":
                result_obj, verdict, final_total = self._execute_strategy_evolution_job(handle)
            else:
                raise ValueError(f"Unsupported job_type: {handle.job_type!r}")

            if handle.cancel_event.is_set():
                raise _JobCancelledException()

            clean_result = _normalize_canonical_json_obj(result_obj, strip_volatile=False)
            result_json_str = json.dumps(clean_result, ensure_ascii=False, allow_nan=False)
            result_sha = compute_canonical_result_sha256(handle.job_type, clean_result)
            finished_iso = _utc_iso_now()

            # Atomic CAS commit: ONLY commits if status is STILL 'RUNNING' (zero partial commit on cancel!)
            db = handle.session_factory()
            try:
                db.query(LocalResearchJob).filter(
                    LocalResearchJob.job_id == handle.job_id,
                    LocalResearchJob.status == "RUNNING",
                ).update(
                    {
                        LocalResearchJob.status: "SUCCEEDED",
                        LocalResearchJob.stage: "COMPLETED",
                        LocalResearchJob.progress_done: int(final_total),
                        LocalResearchJob.progress_total: int(final_total),
                        LocalResearchJob.validation_verdict: verdict,
                        LocalResearchJob.result_json: result_json_str,
                        LocalResearchJob.result_sha256: result_sha,
                        LocalResearchJob.finished_at_utc: finished_iso,
                        LocalResearchJob.error_code: None,
                        LocalResearchJob.error_message: None,
                    },
                    synchronize_session=False,
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

        except _JobCancelledException:
            # Ensure DB row reflects CANCELLED with NULL result
            db = handle.session_factory()
            try:
                now_iso = _utc_iso_now()
                db.query(LocalResearchJob).filter(
                    LocalResearchJob.job_id == handle.job_id,
                    LocalResearchJob.status.in_(("QUEUED", "RUNNING")),
                ).update(
                    {
                        LocalResearchJob.status: "CANCELLED",
                        LocalResearchJob.stage: "CANCELLED",
                        LocalResearchJob.cancelled_at_utc: now_iso,
                        LocalResearchJob.finished_at_utc: now_iso,
                        LocalResearchJob.result_json: None,
                        LocalResearchJob.result_sha256: None,
                    },
                    synchronize_session=False,
                )
                db.commit()
            except Exception:
                db.rollback()
            finally:
                db.close()

        except Exception as exc:
            err_code, err_msg = _sanitize_error_message(exc)
            db = handle.session_factory()
            try:
                now_iso = _utc_iso_now()
                db.query(LocalResearchJob).filter(
                    LocalResearchJob.job_id == handle.job_id,
                    LocalResearchJob.status.in_(("QUEUED", "RUNNING")),
                ).update(
                    {
                        LocalResearchJob.status: "FAILED",
                        LocalResearchJob.stage: "FAILED",
                        LocalResearchJob.error_code: err_code,
                        LocalResearchJob.error_message: err_msg,
                        LocalResearchJob.finished_at_utc: now_iso,
                        LocalResearchJob.result_json: None,
                        LocalResearchJob.result_sha256: None,
                    },
                    synchronize_session=False,
                )
                db.commit()
            except Exception:
                db.rollback()
            finally:
                db.close()

        finally:
            with self._lock:
                self._active_handles.pop(handle.job_id, None)


local_job_manager = LocalJobManager()


def recover_interrupted_local_jobs(target_engine: Optional[Any] = None) -> int:
    """Mark orphaned RUNNING/QUEUED local research jobs from dead runs as FAILED (INTERRUPTED_BY_RESTART)."""
    import database

    eng = target_engine or database.engine
    if eng.dialect.name == "sqlite":
        db_file = eng.url.database
        if db_file and db_file != ":memory:" and not Path(db_file).exists():
            return 0
    try:
        if not sa_inspect(eng).has_table("local_research_jobs"):
            return 0
    except Exception:
        return 0

    bound_factory = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    live_ids = local_job_manager.active_job_ids()
    now_iso = _utc_iso_now()

    db = bound_factory()
    try:
        candidates = (
            db.query(LocalResearchJob)
            .filter(LocalResearchJob.status.in_(("RUNNING", "QUEUED")))
            .all()
        )
        recovered = 0
        for row in candidates:
            if row.worker_run_id == PROCESS_RUN_ID and row.job_id in live_ids:
                continue
            row.status = "FAILED"
            row.stage = "INTERRUPTED"
            row.error_code = "INTERRUPTED_BY_RESTART"
            row.error_message = "Job interrupted by process termination or restart before completion."
            row.finished_at_utc = now_iso
            row.result_json = None
            row.result_sha256 = None
            recovered += 1
        if recovered > 0:
            db.commit()
        return recovered
    except Exception as exc:
        db.rollback()
        logger.warning("Failed to recover interrupted local jobs: %s", exc)
        return 0
    finally:
        db.close()
