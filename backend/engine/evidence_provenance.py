"""Server-generated evidence envelopes for immutable strategy versions.

The version-freeze API must never trust metric dictionaries supplied by a
browser. Evolution and portfolio backtests append every run to the server-side
research ledger. This module stores a versioned envelope in that ledger and
resolves it back only when the code, parameters, interval, universe, dataset
and execution configuration all match.

Client-uploaded bars remain useful for research. They deliberately cannot
qualify a strategy for formal notifications or virtual-paper graduation.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Mapping, Optional, Sequence

from engine.param_parser import compute_params_signature

STRATEGY_EVIDENCE_SCHEMA = "quantpilot.strategy_evidence.v2"
STRATEGY_EVIDENCE_RUN_KINDS = frozenset({"EVOLUTION_SEARCH", "PORTFOLIO_BACKTEST"})
FORMAL_DATA_SOURCES = frozenset({"SERVER_MARKET_DATA"})
FORMAL_EVIDENCE_RUN_KINDS = frozenset({"EVOLUTION_SEARCH"})


def _mapping(value: Any) -> Optional[Dict[str, Any]]:
    return dict(value) if isinstance(value, Mapping) else None


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def compute_evidence_config_fingerprint(config: Any) -> str:
    """Return a deterministic identity for every input that can change results."""
    clean = dict(config) if isinstance(config, Mapping) else {}
    return hashlib.sha256(_canonical_json(clean).encode("utf-8")).hexdigest()


def compute_prepared_dataset_fingerprint(prepared: Any) -> str:
    """Hash the normalized OHLCV content, not just symbols and date bounds.

    The ledger already stores a lightweight scope fingerprint. That is useful
    for pollution grouping, but it cannot distinguish a legitimate market bar
    from a client-crafted replacement with the same symbol/date shape. This
    content hash closes that gap and includes the benchmark series.
    """
    digest = hashlib.sha256()
    ohlcv_by_symbol = getattr(prepared, "ohlcv_by_symbol", {}) or {}
    for symbol in sorted(str(s) for s in ohlcv_by_symbol):
        digest.update(b"symbol\0")
        digest.update(symbol.encode("utf-8"))
        digest.update(b"\n")
        frame = ohlcv_by_symbol[symbol]
        for date_key, row in frame.iterrows():
            values = [
                str(date_key),
                float(row.get("open")),
                float(row.get("high")),
                float(row.get("low")),
                float(row.get("close")),
                float(row.get("volume") or 0.0),
            ]
            digest.update(_canonical_json(values).encode("utf-8"))
            digest.update(b"\n")

    benchmark_symbol = str(getattr(prepared, "benchmark_symbol", "") or "").strip().upper()
    benchmark_df = getattr(prepared, "benchmark_df", None)
    digest.update(b"benchmark\0")
    digest.update(benchmark_symbol.encode("utf-8"))
    digest.update(b"\n")
    if benchmark_df is not None:
        for date_key, row in benchmark_df.iterrows():
            values = [
                str(date_key),
                float(row.get("open")),
                float(row.get("high")),
                float(row.get("low")),
                float(row.get("close")),
                float(row.get("volume") or 0.0),
            ]
            digest.update(_canonical_json(values).encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def build_strategy_evidence_envelope(
    *,
    kind: str,
    code_hash: str,
    params: Mapping[str, Any],
    interval: str = "1d",
    is_metrics: Any = None,
    oos_metrics: Any = None,
    holdout_metrics: Any = None,
    full_metrics: Any = None,
    stress_2x_return_pct: Optional[float] = None,
    dataset_scope_fingerprint: Optional[str] = None,
    dataset_content_fingerprint: Optional[str] = None,
    data_source: str = "UNKNOWN",
    data_as_of: Optional[str] = None,
    evidence_config: Optional[Mapping[str, Any]] = None,
    execution_config: Optional[Mapping[str, Any]] = None,
    universe_symbols: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Build the canonical payload persisted in ``EngineResearchTrial.metrics_json``."""
    clean_params = dict(params or {})
    clean_config = dict(evidence_config or {})
    clean_execution_config = dict(execution_config or {})
    source = str(data_source or "UNKNOWN").strip().upper()
    envelope: Dict[str, Any] = {
        "schema": STRATEGY_EVIDENCE_SCHEMA,
        "kind": str(kind or "").strip().lower(),
        "code_hash": str(code_hash or "").strip(),
        "params": clean_params,
        "params_signature": compute_params_signature(clean_params),
        "interval": str(interval or "1d").strip().lower(),
        "is_metrics": _mapping(is_metrics),
        "oos_metrics": _mapping(oos_metrics),
        "holdout_metrics": _mapping(holdout_metrics),
        "full_metrics": _mapping(full_metrics),
        "data_source": source,
        "data_as_of": str(data_as_of).strip() if data_as_of else None,
        "dataset_scope_fingerprint": str(dataset_scope_fingerprint or "").strip() or None,
        "dataset_content_fingerprint": str(dataset_content_fingerprint or "").strip() or None,
        "universe_symbols": sorted(
            {str(symbol).strip().upper() for symbol in (universe_symbols or ()) if str(symbol).strip()}
        ),
        "evidence_config": clean_config,
        "evidence_config_fingerprint": (
            compute_evidence_config_fingerprint(clean_config) if clean_config else None
        ),
        "execution_config": clean_execution_config,
        "execution_config_fingerprint": (
            compute_evidence_config_fingerprint(clean_execution_config)
            if clean_execution_config
            else None
        ),
    }
    if stress_2x_return_pct is not None:
        envelope["stress_2x_return_pct"] = float(stress_2x_return_pct)
    return envelope


def _empty_result(
    code: str,
    message_zh: str,
    *,
    evidence_run_id: Optional[str] = None,
    audit: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "ok": False,
        "formal_eligible": False,
        "code": code,
        "message_zh": message_zh,
        "metrics_is": None,
        "metrics_oos": None,
        "metrics_holdout": None,
        "metrics_full": None,
        "evidence_run_id": evidence_run_id,
        "audit": dict(audit or {}),
    }


def _holdout_unseal_counts(window_keys: Sequence[str]) -> Dict[str, int]:
    keys = sorted({str(key).strip() for key in window_keys if str(key).strip()})
    if not keys:
        return {}
    import database
    from models.engine_models import EngineResearchTrial
    from sqlalchemy import func

    db = database.SessionLocal()
    try:
        rows = (
            db.query(
                EngineResearchTrial.holdout_window_key,
                func.count(EngineResearchTrial.id),
            )
            .filter(
                EngineResearchTrial.holdout_window_key.in_(keys),
                EngineResearchTrial.holdout_unsealed.is_(True),
                EngineResearchTrial.status == "SUCCEEDED",
            )
            .group_by(EngineResearchTrial.holdout_window_key)
            .all()
        )
        return {str(key): int(count or 0) for key, count in rows if key}
    finally:
        db.close()


def verify_evidence_row(
    row: Any,
    *,
    expected_kind: str,
    expected_code_hash: str,
    expected_params: Mapping[str, Any],
    expected_interval: str,
    expected_universe_ref: str,
    expected_config: Optional[Mapping[str, Any]] = None,
    expected_config_fingerprint: Optional[str] = None,
    expected_execution_config: Optional[Mapping[str, Any]] = None,
    expected_execution_config_fingerprint: Optional[str] = None,
    expected_dataset_content_fingerprint: Optional[str] = None,
    expected_universe_symbols: Optional[Sequence[str]] = None,
    current_holdout_unseal_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Verify a preloaded ledger row without opening another database session."""
    if row is None:
        return _empty_result(
            "EVIDENCE_RUN_NOT_FOUND",
            "证据不足：找不到该服务端回测/进化运行记录。",
        )

    run_id = str(getattr(row, "experiment_uid", None) or "").strip() or None
    if str(row.status or "").upper() != "SUCCEEDED":
        return _empty_result(
            "EVIDENCE_RUN_NOT_SUCCESSFUL",
            f"证据不足：该运行状态为 {row.status}，不能用于策略准入。",
            evidence_run_id=run_id,
        )
    if str(row.run_kind or "").upper() not in STRATEGY_EVIDENCE_RUN_KINDS:
        return _empty_result(
            "EVIDENCE_RUN_KIND_INVALID",
            "证据不足：该运行不是策略回测或参数进化，不能用于版本固化。",
            evidence_run_id=run_id,
        )
    try:
        envelope = json.loads(row.metrics_json or "{}")
    except (TypeError, ValueError):
        envelope = {}
    if not isinstance(envelope, Mapping) or envelope.get("schema") != STRATEGY_EVIDENCE_SCHEMA:
        return _empty_result(
            "EVIDENCE_SCHEMA_INVALID",
            "证据不足：该运行缺少可验证的服务端证据封装，请重新运行回测或参数进化。",
            evidence_run_id=run_id,
        )

    clean_params = dict(expected_params or {})
    expected_signature = compute_params_signature(clean_params)
    checks = {
        "kind": str(envelope.get("kind") or "").lower() == str(expected_kind or "").lower()
        and str(row.kind or "").lower() == str(expected_kind or "").lower(),
        "code_hash": str(envelope.get("code_hash") or "") == str(expected_code_hash or "")
        and str(row.code_hash or "") == str(expected_code_hash or ""),
        "params": str(envelope.get("params_signature") or "") == expected_signature,
        "interval": str(envelope.get("interval") or "1d").lower()
        == str(expected_interval or "1d").lower(),
        "universe_ref": str(row.universe_ref or "") == str(expected_universe_ref or ""),
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        labels = {
            "kind": "策略类型",
            "code_hash": "代码版本",
            "params": "参数",
            "interval": "运行周期",
            "universe_ref": "股票池",
        }
        return _empty_result(
            "EVIDENCE_IDENTITY_MISMATCH",
            "该运行与待冻结策略的"
            + "、".join(labels.get(name, name) for name in failed)
            + "不一致，已拒绝复用。",
            evidence_run_id=run_id,
            audit={"identity_checks": checks, "failed": failed},
        )

    envelope_config = _mapping(envelope.get("evidence_config")) or {}
    recomputed_config_fingerprint = (
        compute_evidence_config_fingerprint(envelope_config) if envelope_config else None
    )
    stated_config_fingerprint = str(envelope.get("evidence_config_fingerprint") or "").strip() or None
    expected_fp = str(expected_config_fingerprint or "").strip() or None
    computed_expected_fp: Optional[str] = None
    if expected_config is not None:
        computed_expected_fp = compute_evidence_config_fingerprint(expected_config)

    dataset_scope_fingerprint = str(envelope.get("dataset_scope_fingerprint") or "").strip() or None
    dataset_content_fingerprint = str(envelope.get("dataset_content_fingerprint") or "").strip() or None
    data_source = str(envelope.get("data_source") or "UNKNOWN").strip().upper()
    execution_config = _mapping(envelope.get("execution_config")) or {}
    recomputed_execution_fingerprint = (
        compute_evidence_config_fingerprint(execution_config) if execution_config else None
    )
    stated_execution_fingerprint = (
        str(envelope.get("execution_config_fingerprint") or "").strip() or None
    )
    expected_execution_fingerprint = (
        str(expected_execution_config_fingerprint or "").strip() or None
    )
    if expected_execution_config is not None:
        expected_execution_fingerprint = compute_evidence_config_fingerprint(
            expected_execution_config
        )
    envelope_universe_symbols = sorted(
        {
            str(symbol).strip().upper()
            for symbol in (envelope.get("universe_symbols") or [])
            if str(symbol).strip()
        }
    )
    expected_symbols = sorted(
        {
            str(symbol).strip().upper()
            for symbol in (expected_universe_symbols or [])
            if str(symbol).strip()
        }
    )
    formal_blocks: list[str] = []
    if not envelope_config:
        formal_blocks.append("缺少固化回测配置")
    if recomputed_config_fingerprint is None or stated_config_fingerprint != recomputed_config_fingerprint:
        formal_blocks.append("回测配置指纹无效")
    if expected_fp and stated_config_fingerprint != expected_fp:
        formal_blocks.append("待固化配置与证据运行不一致")
    if (
        computed_expected_fp is not None
        and stated_config_fingerprint != computed_expected_fp
    ):
        formal_blocks.append("策略版本保存的回测配置与证据不一致")
    if not dataset_scope_fingerprint or dataset_scope_fingerprint != str(row.dataset_fingerprint or ""):
        formal_blocks.append("数据集作用域指纹无效")
    if not dataset_content_fingerprint:
        formal_blocks.append("缺少行情内容指纹")
    if not envelope_universe_symbols:
        formal_blocks.append("缺少冻结股票池成员")
    expected_dataset_content = (
        str(expected_dataset_content_fingerprint or "").strip() or None
    )
    if expected_dataset_content and dataset_content_fingerprint != expected_dataset_content:
        formal_blocks.append("版本保存的行情内容指纹与证据不一致")
    if data_source not in FORMAL_DATA_SOURCES:
        formal_blocks.append("非服务端行情不能用于正式准入")
    if str(row.run_kind or "").upper() not in FORMAL_EVIDENCE_RUN_KINDS:
        formal_blocks.append("仅参数进化的三段证据可用于正式准入")
    if str(row.run_kind or "").upper() == "EVOLUTION_SEARCH" and not bool(row.holdout_unsealed):
        formal_blocks.append("缺少已解封的独立保留区证据")
    if (
        str(row.run_kind or "").upper() == "EVOLUTION_SEARCH"
        and not str(row.holdout_window_key or "").strip()
    ):
        formal_blocks.append("缺少可追溯的独立保留区编号")
    current_unseal_count = (
        int(current_holdout_unseal_count)
        if current_holdout_unseal_count is not None
        else None
    )
    current_polluted = False
    if current_unseal_count is not None:
        from engine.factors.analyzer import HOLDOUT_UNSEAL_POLLUTION_LIMIT

        current_polluted = (
            current_unseal_count > HOLDOUT_UNSEAL_POLLUTION_LIMIT
        )
    if bool(row.holdout_polluted) or current_polluted:
        formal_blocks.append("同一保留集已重复解封，证据已 polluted")
    if not execution_config:
        formal_blocks.append("缺少实际执行配置")
    if (
        recomputed_execution_fingerprint is None
        or stated_execution_fingerprint != recomputed_execution_fingerprint
    ):
        formal_blocks.append("实际执行配置指纹无效")
    if (
        expected_execution_fingerprint
        and stated_execution_fingerprint != expected_execution_fingerprint
    ):
        formal_blocks.append("策略版本绑定的执行配置与证据不一致")
    if expected_symbols and expected_symbols != envelope_universe_symbols:
        formal_blocks.append("策略版本绑定的股票池成员与证据不一致")

    full_metrics = _mapping(envelope.get("full_metrics"))
    if full_metrics is not None and envelope.get("stress_2x_return_pct") is not None:
        full_metrics["stress_2x_return_pct"] = envelope["stress_2x_return_pct"]
    audit = {
        "data_source": data_source,
        "data_as_of": envelope.get("data_as_of"),
        "dataset_scope_fingerprint": dataset_scope_fingerprint,
        "dataset_content_fingerprint": dataset_content_fingerprint,
        "evidence_config": envelope_config,
        "evidence_config_fingerprint": stated_config_fingerprint,
        "execution_config": execution_config,
        "execution_config_fingerprint": stated_execution_fingerprint,
        "universe_symbols": envelope_universe_symbols,
        "holdout_unsealed": bool(row.holdout_unsealed),
        "holdout_polluted": bool(row.holdout_polluted) or current_polluted,
        "current_holdout_unseal_count": current_unseal_count,
        "formal_blocks": formal_blocks,
    }
    formal_eligible = not formal_blocks
    return {
        "ok": True,
        "formal_eligible": formal_eligible,
        "code": "EVIDENCE_VERIFIED" if formal_eligible else "EVIDENCE_FORMALITY_BLOCKED",
        "message_zh": (
            "服务端回测/进化证据已核验。"
            if formal_eligible
            else "证据身份有效，但不能用于正式准入："
            + "；".join(formal_blocks)
            + "。可保留为研究观察。"
        ),
        "metrics_is": _mapping(envelope.get("is_metrics")),
        "metrics_oos": _mapping(envelope.get("oos_metrics")),
        "metrics_holdout": _mapping(envelope.get("holdout_metrics")),
        "metrics_full": full_metrics,
        "evidence_run_id": run_id,
        "audit": audit,
    }


def load_verified_evidence(
    evidence_run_id: Optional[str],
    *,
    expected_kind: str,
    expected_code_hash: str,
    expected_params: Mapping[str, Any],
    expected_interval: str,
    expected_universe_ref: str,
    expected_config: Optional[Mapping[str, Any]] = None,
    expected_config_fingerprint: Optional[str] = None,
    expected_execution_config: Optional[Mapping[str, Any]] = None,
    expected_execution_config_fingerprint: Optional[str] = None,
    expected_dataset_content_fingerprint: Optional[str] = None,
    expected_universe_symbols: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Resolve one server-generated evidence run and verify its exact identity."""
    run_id = str(evidence_run_id or "").strip()
    if not run_id:
        return _empty_result(
            "EVIDENCE_RUN_REQUIRED",
            "证据不足：未提供服务端回测/进化运行 ID，只能冻结为研究草稿。",
        )

    import database
    from models.engine_models import EngineResearchTrial

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineResearchTrial).filter_by(experiment_uid=run_id).first()
        unseal_counts = (
            _holdout_unseal_counts([str(row.holdout_window_key)])
            if row is not None and row.holdout_window_key
            else {}
        )
        return verify_evidence_row(
            row,
            expected_kind=expected_kind,
            expected_code_hash=expected_code_hash,
            expected_params=expected_params,
            expected_interval=expected_interval,
            expected_universe_ref=expected_universe_ref,
            expected_config=expected_config,
            expected_config_fingerprint=expected_config_fingerprint,
            expected_execution_config=expected_execution_config,
            expected_execution_config_fingerprint=expected_execution_config_fingerprint,
            expected_dataset_content_fingerprint=expected_dataset_content_fingerprint,
            expected_universe_symbols=expected_universe_symbols,
            current_holdout_unseal_count=unseal_counts.get(
                str(getattr(row, "holdout_window_key", "") or "")
            ),
        )
    finally:
        db.close()


def load_verified_evidence_batch(requests: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Verify many evidence identities with one database query.

    ``requests`` entries use the same expected_* keys accepted by
    ``load_verified_evidence`` plus ``evidence_run_id``.
    """
    run_ids = {
        str(item.get("evidence_run_id") or "").strip()
        for item in requests
        if str(item.get("evidence_run_id") or "").strip()
    }
    rows_by_id: Dict[str, Any] = {}
    unseal_counts: Dict[str, int] = {}
    if run_ids:
        import database
        from models.engine_models import EngineResearchTrial

        database.ensure_engine_tables()
        db = database.SessionLocal()
        try:
            rows = (
                db.query(EngineResearchTrial)
                .filter(EngineResearchTrial.experiment_uid.in_(sorted(run_ids)))
                .all()
            )
            rows_by_id = {str(row.experiment_uid): row for row in rows}
            unseal_counts = _holdout_unseal_counts(
                [
                    str(row.holdout_window_key)
                    for row in rows
                    if row.holdout_window_key
                ]
            )
        finally:
            db.close()

    results: Dict[str, Dict[str, Any]] = {}
    for item in requests:
        run_id = str(item.get("evidence_run_id") or "").strip()
        key = str(item.get("request_key") or run_id)
        results[key] = verify_evidence_row(
            rows_by_id.get(run_id),
            expected_kind=str(item.get("expected_kind") or ""),
            expected_code_hash=str(item.get("expected_code_hash") or ""),
            expected_params=item.get("expected_params")
            if isinstance(item.get("expected_params"), Mapping)
            else {},
            expected_interval=str(item.get("expected_interval") or "1d"),
            expected_universe_ref=str(item.get("expected_universe_ref") or ""),
            expected_config=item.get("expected_config")
            if isinstance(item.get("expected_config"), Mapping)
            else None,
            expected_config_fingerprint=str(item.get("expected_config_fingerprint") or "") or None,
            expected_execution_config=item.get("expected_execution_config")
            if isinstance(item.get("expected_execution_config"), Mapping)
            else None,
            expected_execution_config_fingerprint=str(
                item.get("expected_execution_config_fingerprint") or ""
            )
            or None,
            expected_dataset_content_fingerprint=str(
                item.get("expected_dataset_content_fingerprint") or ""
            )
            or None,
            expected_universe_symbols=item.get("expected_universe_symbols")
            if isinstance(item.get("expected_universe_symbols"), (list, tuple))
            else None,
            current_holdout_unseal_count=unseal_counts.get(
                str(getattr(rows_by_id.get(run_id), "holdout_window_key", "") or "")
            ),
        )
    return results


__all__ = [
    "FORMAL_DATA_SOURCES",
    "STRATEGY_EVIDENCE_SCHEMA",
    "build_strategy_evidence_envelope",
    "compute_evidence_config_fingerprint",
    "compute_prepared_dataset_fingerprint",
    "load_verified_evidence",
    "load_verified_evidence_batch",
    "verify_evidence_row",
]
