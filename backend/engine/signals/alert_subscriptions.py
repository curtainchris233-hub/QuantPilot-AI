"""Signal-Only Indicator / Pattern / Builtin-Signal Alert Subscriptions (`v5.0`).

Inspired by QuantDinger's IndicatorSignalAlertService (Apache-2.0):
- Users bind any built-in signal, 36-pattern combo, or Indicator V2 template to a
  single symbol, custom list, or any of the 19 Longbridge Watchlist Groups.
- Supports CRUD, pause/resume, immediate diagnostic test (`evaluate_subscription_now`),
  and immutable trigger logging (`EngineSignalTriggerLog`).
- Strictly SIGNAL-ONLY: never accesses broker credentials and never places live orders.
"""

from __future__ import annotations

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd
from sqlalchemy.exc import IntegrityError

import database
from data_gateway.gateway import gateway
from engine.dsl_compiler import DslSyntaxError, compile_strategy_dsl
from engine.sandbox_runner import run_indicator_v2
from engine.signals.pattern_matrix import PATTERN_META_BY_KEY, evaluate_pattern_combo
from engine.signals.signal_backtester import _bars_to_df
from engine.signals.signal_registry import evaluate_signal_series, get_signal_spec
from engine.strategy_dsl_snapshot import evaluate_dsl_snapshot
from engine.universe_scope import (
    DEFAULT_SCOPE_LIMIT,
    MAX_SCOPE_LIMIT,
    SCOPE_MODE_FULL,
    SCOPE_MODE_LIMITED,
    ScopeLimitExceeded,
    normalize_scope_request,
    resolve_universe_scope,
    scope_declaration_from_spec,
)
from library.catalog import get_library_item
from models.engine_models import EngineSignalSubscription, EngineSignalTriggerLog, EngineStrategySource

logger = logging.getLogger(__name__)

VALID_SOURCE_KINDS = ("builtin_signal", "pattern_combo", "indicator_v2", "strategy_source")
VALID_TIMEFRAMES = ("15m", "60m", "1h", "1d")
#: 提醒扫描与试算、回测、模拟运行共用同一能力上限。
ALERT_SCOPE_CEILING = MAX_SCOPE_LIMIT
#: 触发日志的 K 线时间字段长度；保留完整闭合时间，小时线才能被准确定位。
MAX_BAR_LABEL_LEN = 32
#: 订阅保存了策略源码快照，评估只读快照，不跟随策略源后续编辑。
SNAPSHOT_STATUS_FROZEN = "FROZEN"
#: 历史订阅没有快照，仍按当前策略源评估（保持旧行为，不回填历史）。
SNAPSHOT_STATUS_LEGACY_LIVE = "LEGACY_LIVE_SOURCE"
#: 非条件规则订阅，与策略版本冻结无关。
SNAPSHOT_STATUS_NOT_APPLICABLE = "NOT_APPLICABLE"
DUE_INTERVAL_SECONDS = {
    "15m": 14 * 60,
    "60m": 55 * 60,
    "1h": 55 * 60,
    "1d": 20 * 60 * 60,
}


def _canonical_identity_hash(payload: Mapping[str, Any]) -> str:
    identity = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _trigger_rule_identity(
    source_kind: str,
    source_ref: str,
    *,
    effective_params: Mapping[str, Any],
    rule_code_hash: Optional[str],
    universe_ref: str,
    scope_id: str,
    scope_mode: str,
    scope_limit: Optional[int],
    members_hash: str,
) -> str:
    """Hash the exact rule version that produced one trigger.

    The same closed bar may legitimately produce another auditable trigger after
    an explicit strategy snapshot upgrade. Scope is part of the identity because
    changing the frozen universe can change which symbols participate in a
    cross-sectional rule.
    """
    return _canonical_identity_hash(
        {
            "schema": "quantpilot.alert_rule.v2",
            "source_kind": str(source_kind or ""),
            "source_ref": str(source_ref or ""),
            "effective_params": dict(effective_params or {}),
            "rule_code_hash": str(rule_code_hash or ""),
            "scope": {
                "universe_ref": str(universe_ref or ""),
                "scope_id": str(scope_id or ""),
                "scope_mode": str(scope_mode or ""),
                "scope_limit": int(scope_limit) if scope_limit is not None else None,
                "members_hash": str(members_hash or ""),
            },
        }
    )


def _trigger_dedupe_key(
    subscription_id: int,
    source_kind: str,
    source_ref: str,
    symbol: str,
    bar_label: Optional[str],
    rule_version_hash: str,
) -> str:
    identity = json.dumps(
        [
            int(subscription_id),
            str(source_kind or ""),
            str(source_ref or ""),
            str(symbol or "").strip().upper(),
            str(bar_label or ""),
            str(rule_version_hash or ""),
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _load_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _safe_error_message(exc: BaseException) -> str:
    message = " ".join(str(exc or "").split()).strip()
    return f"{type(exc).__name__}: {message}"[:240] if message else type(exc).__name__


def _mark_subscription_attempt(sub_id: int) -> None:
    db = database.SessionLocal()
    try:
        row = db.query(EngineSignalSubscription).filter_by(id=int(sub_id)).first()
        if row is None:
            return
        row.last_attempt_at = _naive_utc_now()
        row.last_run_status = "RUNNING"
        db.commit()
    finally:
        db.close()


def _mark_subscription_failure(sub_id: int, exc: BaseException) -> None:
    db = database.SessionLocal()
    try:
        row = db.query(EngineSignalSubscription).filter_by(id=int(sub_id)).first()
        if row is None:
            return
        now = _naive_utc_now()
        row.last_attempt_at = row.last_attempt_at or now
        row.last_failure_at = now
        row.last_run_status = "FAILED"
        row.last_error_zh = _safe_error_message(exc)
        row.consecutive_failures = int(row.consecutive_failures or 0) + 1
        db.commit()
    finally:
        db.close()


def _next_run_at(row: EngineSignalSubscription) -> Optional[datetime]:
    if row.status != "RUNNING":
        return None
    base = getattr(row, "last_attempt_at", None) or row.last_evaluated_at
    if base is None:
        return None
    seconds = DUE_INTERVAL_SECONDS.get(row.timeframe, DUE_INTERVAL_SECONDS["1d"])
    return base + timedelta(seconds=seconds)


def _compile_snapshot_code(source_code: str) -> str:
    """Validate one frozen DSL rule payload and return its compiled `code_hash`."""
    try:
        program = compile_strategy_dsl(source_code)
    except DslSyntaxError as exc:
        raise ValueError(f"条件规则无法编译，已拒绝冻结当前版本：{exc}") from exc
    except Exception as exc:  # pragma: no cover - defensive
        raise ValueError(f"条件规则无法编译，已拒绝冻结当前版本：{_safe_error_message(exc)}") from exc
    return str(program.code_hash)


def _declared_scope_of_code(source_code: str) -> tuple[Optional[str], Optional[int]]:
    """Read the scope a frozen rule declares, so alerts scan exactly what the rule says."""
    mode, limit = scope_declaration_from_spec(source_code)
    if mode is not None or limit is not None:
        return mode, limit
    try:
        program = compile_strategy_dsl(source_code)
    except Exception:
        return None, None
    return program.scope_mode, program.scope_limit


def _declared_custom_symbols_of_code(source_code: str) -> Optional[List[str]]:
    """Return an explicitly declared custom universe, or None when the rule has none."""
    try:
        spec = json.loads(source_code)
    except Exception:
        return None
    if not isinstance(spec, Mapping):
        return None
    raw = spec.get("custom_symbols") or spec.get("symbols")
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = raw.replace(";", ",").split(",")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return None
    return list(
        dict.fromkeys(
            str(symbol).strip().upper()
            for symbol in raw
            if str(symbol).strip()
        )
    )


def _normalize_subscription_scope(
    scope_mode: Any,
    scope_limit: Any,
    *,
    fallback_limit: int = DEFAULT_SCOPE_LIMIT,
) -> tuple[str, Optional[int]]:
    """Validate a requested alert scope, refusing anything above the capability ceiling."""
    try:
        return normalize_scope_request(
            scope_mode,
            scope_limit,
            fallback_mode=SCOPE_MODE_LIMITED,
            fallback_limit=fallback_limit,
            ceiling=ALERT_SCOPE_CEILING,
        )
    except ScopeLimitExceeded as exc:
        raise ValueError(
            f"{exc.message} 提醒扫描上限为 {ALERT_SCOPE_CEILING} 只。"
        ) from exc
    except ValueError as exc:
        raise ValueError(str(exc)) from exc


def _validate_subscription_scope(
    *,
    universe_ref: str,
    custom_symbols: Optional[Sequence[str]],
    scope_mode: Optional[str],
    scope_limit: Optional[int],
):
    """Fail at creation/update time when the declared scope cannot be scanned."""
    try:
        return resolve_universe_scope(
            universe_ref=universe_ref,
            custom_symbols=custom_symbols,
            scope_mode=scope_mode,
            scope_limit=scope_limit,
            fallback_mode=SCOPE_MODE_LIMITED,
            fallback_limit=ALERT_SCOPE_CEILING,
            ceiling=ALERT_SCOPE_CEILING,
        )
    except ScopeLimitExceeded as exc:
        raise ValueError(f"{exc.message} 提醒扫描上限为 {ALERT_SCOPE_CEILING} 只。") from exc
    except ValueError as exc:
        raise ValueError(f"标的池无法解析：{exc}") from exc


def _describe_strategy_source(row: Optional[EngineStrategySource]) -> Optional[Dict[str, Any]]:
    """Summarise the *current* strategy source so the UI can decide whether an upgrade exists."""
    if row is None:
        return None
    code_hash: Optional[str] = None
    compile_error: Optional[str] = None
    try:
        code_hash = _compile_snapshot_code(row.source_code)
    except ValueError as exc:
        compile_error = str(exc)
    return {
        "id": int(row.id),
        "name_zh": row.name_zh,
        "kind": row.kind,
        "is_archived": bool(row.is_archived),
        "updated_at": row.updated_at,
        "code_hash": code_hash,
        "compile_error": compile_error,
    }


def _load_current_strategy_source(source_ref: str) -> Optional[Dict[str, Any]]:
    """Read the current (possibly archived) strategy source for one subscription."""
    if not str(source_ref or "").isdigit():
        return None
    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategySource).filter_by(id=int(source_ref)).first()
        return _describe_strategy_source(row)
    finally:
        db.close()


def _load_current_strategy_sources(source_refs: Sequence[str]) -> Dict[int, Dict[str, Any]]:
    """Batch variant of `_load_current_strategy_source` to avoid N+1 reads when listing."""
    ids = sorted({int(ref) for ref in source_refs if str(ref or "").isdigit()})
    if not ids:
        return {}
    db = database.SessionLocal()
    try:
        rows = db.query(EngineStrategySource).filter(EngineStrategySource.id.in_(ids)).all()
        return {int(row.id): desc for row in rows if (desc := _describe_strategy_source(row)) is not None}
    finally:
        db.close()


def _effective_snapshot_status(row: EngineSignalSubscription) -> str:
    """Resolve the snapshot status without rewriting historical rows."""
    status = str(getattr(row, "snapshot_status", None) or "").strip().upper()
    if status:
        return status
    if row.source_kind != "strategy_source":
        return SNAPSHOT_STATUS_NOT_APPLICABLE
    if str(getattr(row, "source_code_snapshot", None) or "").strip():
        return SNAPSHOT_STATUS_FROZEN
    return SNAPSHOT_STATUS_LEGACY_LIVE


def _snapshot_fields(
    row: EngineSignalSubscription,
    *,
    current_source: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the version-freeze block of a subscription response."""
    frozen_hash = getattr(row, "source_code_hash", None)
    frozen_updated_at = getattr(row, "snapshot_source_updated_at", None)
    if row.source_kind != "strategy_source":
        return {
            "snapshot_status": SNAPSHOT_STATUS_NOT_APPLICABLE,
            "snapshot_code_hash": None,
            "snapshot_source_updated_at": None,
            "strategy_source_updated_at": None,
            "strategy_source_code_hash": None,
            "strategy_source_available": False,
            "snapshot_outdated": None,
        }

    if current_source is None:
        current_source = _load_current_strategy_source(row.source_ref)
    current_hash = (current_source or {}).get("code_hash")
    available = bool(
        current_source
        and not current_source.get("is_archived")
        and current_source.get("kind") == "dsl_cross_section"
        and current_source.get("code_hash")
    )
    outdated: Optional[bool]
    if frozen_hash and current_hash:
        outdated = bool(str(frozen_hash) != str(current_hash))
    else:
        outdated = None
    return {
        "snapshot_status": _effective_snapshot_status(row),
        "snapshot_code_hash": frozen_hash,
        "snapshot_source_updated_at": _iso_utc(frozen_updated_at),
        "strategy_source_updated_at": _iso_utc((current_source or {}).get("updated_at")),
        "strategy_source_code_hash": current_hash,
        "strategy_source_available": available,
        "snapshot_outdated": outdated,
    }


def serialize_subscription(
    row: EngineSignalSubscription,
    *,
    current_source: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    payload = {
        "id": row.id,
        "name_zh": row.name_zh,
        "source_kind": row.source_kind,
        "source_ref": row.source_ref,
        "universe_ref": row.universe_ref,
        "custom_symbols": _load_json(row.custom_symbols_json, []),
        "timeframe": row.timeframe,
        "scope_mode": getattr(row, "scope_mode", None),
        "scope_limit": getattr(row, "scope_limit", None),
        "params": _load_json(row.params_json, {}),
        "channels": _load_json(row.channels_json, ["browser"]),
        "status": row.status,
        "total_runs": int(row.total_runs or 0),
        "total_triggers": int(row.total_triggers or 0),
        "last_evaluated_at": _iso_utc(row.last_evaluated_at),
        "last_attempt_at": _iso_utc(getattr(row, "last_attempt_at", None)),
        "last_success_at": _iso_utc(getattr(row, "last_success_at", None)),
        "last_failure_at": _iso_utc(getattr(row, "last_failure_at", None)),
        "last_run_status": getattr(row, "last_run_status", None) or "NEVER_RUN",
        "last_error_zh": getattr(row, "last_error_zh", None),
        "consecutive_failures": int(getattr(row, "consecutive_failures", 0) or 0),
        "next_run_at": _iso_utc(_next_run_at(row)),
        "last_summary_zh": row.last_summary_zh,
        "created_at": _iso_utc(row.created_at),
        "updated_at": _iso_utc(row.updated_at),
    }
    payload.update(_snapshot_fields(row, current_source=current_source))
    return payload


def serialize_trigger_log(row: EngineSignalTriggerLog) -> Dict[str, Any]:
    return {
        "id": row.id,
        "subscription_id": row.subscription_id,
        "source_kind": row.source_kind,
        "source_ref": row.source_ref,
        "symbol": row.symbol,
        "symbol_name": row.symbol_name or row.symbol,
        "direction": row.direction,
        "trigger_price": row.trigger_price,
        "bar_label": row.bar_label,
        "title_zh": row.title_zh,
        "reason_zh": row.reason_zh,
        "invalidation_hint_zh": row.invalidation_hint_zh,
        "metadata": _load_json(row.metadata_json, {}),
        "created_at": _iso_utc(row.created_at),
    }


def list_subscriptions() -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        rows = db.query(EngineSignalSubscription).order_by(EngineSignalSubscription.id.desc()).all()
        logs = db.query(EngineSignalTriggerLog).order_by(EngineSignalTriggerLog.id.desc()).limit(40).all()
        current_sources = _load_current_strategy_sources(
            [row.source_ref for row in rows if row.source_kind == "strategy_source"]
        )
        return {
            "count": len(rows),
            "running_count": sum(1 for r in rows if r.status == "RUNNING"),
            "subscriptions": [
                serialize_subscription(
                    r,
                    current_source=current_sources.get(int(r.source_ref))
                    if str(r.source_ref or "").isdigit()
                    else None,
                )
                for r in rows
            ],
            "recent_triggers": [serialize_trigger_log(lg) for lg in logs],
        }
    finally:
        db.close()


def list_trigger_logs(
    *,
    subscription_id: Optional[int] = None,
    symbol: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    limit: int = 200,
    offset: int = 0,
) -> Dict[str, Any]:
    """Query recorded triggers by subscription / symbol / bar-date range.

    The chart must not depend on the global "most recent 40 triggers" list: a busy
    account can push an older, still-relevant trigger out of that window.
    """
    database.ensure_engine_tables()
    safe_limit = max(1, min(int(limit or 200), 500))
    safe_offset = max(0, int(offset or 0))
    symbol_norm = str(symbol or "").strip().upper() or None
    start_norm = str(start or "").strip()[:10] or None
    end_norm = str(end or "").strip()[:10] or None
    end_exclusive: Optional[str] = None
    if end_norm:
        try:
            end_exclusive = (datetime.strptime(end_norm, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"结束日期格式无效：{end}") from exc
    if start_norm:
        try:
            datetime.strptime(start_norm, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"开始日期格式无效：{start}") from exc

    db = database.SessionLocal()
    try:
        if subscription_id is not None:
            exists = (
                db.query(EngineSignalSubscription.id)
                .filter(EngineSignalSubscription.id == int(subscription_id))
                .first()
            )
            if exists is None:
                raise LookupError(f"未找到信号订阅任务 #{subscription_id}")
        query = db.query(EngineSignalTriggerLog)
        if subscription_id is not None:
            query = query.filter(EngineSignalTriggerLog.subscription_id == int(subscription_id))
        if symbol_norm:
            query = query.filter(EngineSignalTriggerLog.symbol == symbol_norm)
        if start_norm:
            query = query.filter(EngineSignalTriggerLog.bar_label >= start_norm)
        if end_exclusive:
            query = query.filter(EngineSignalTriggerLog.bar_label < end_exclusive)
        total = int(query.count())
        rows = (
            query.order_by(EngineSignalTriggerLog.bar_label.desc(), EngineSignalTriggerLog.id.desc())
            .offset(safe_offset)
            .limit(safe_limit)
            .all()
        )
        sub_ids = sorted({int(r.subscription_id) for r in rows if r.subscription_id is not None})
        timeframes: Dict[int, str] = {}
        if sub_ids:
            for sub in (
                db.query(EngineSignalSubscription)
                .filter(EngineSignalSubscription.id.in_(sub_ids))
                .all()
            ):
                timeframes[int(sub.id)] = str(sub.timeframe or "1d")
        items = []
        for row in rows:
            item = serialize_trigger_log(row)
            item["timeframe"] = timeframes.get(int(row.subscription_id or 0))
            items.append(item)
        return {
            "total": total,
            "limit": safe_limit,
            "offset": safe_offset,
            "has_more": bool(safe_offset + len(items) < total),
            "filters": {
                "subscription_id": int(subscription_id) if subscription_id is not None else None,
                "symbol": symbol_norm,
                "start": start_norm,
                "end": end_norm,
            },
            "triggers": items,
        }
    finally:
        db.close()


def create_subscription(payload: Mapping[str, Any]) -> Dict[str, Any]:
    database.ensure_engine_tables()
    name_zh = str(payload.get("name_zh") or "").strip()
    source_kind = str(payload.get("source_kind") or "builtin_signal").strip()
    source_ref = str(payload.get("source_ref") or "").strip()
    if source_kind not in VALID_SOURCE_KINDS:
        raise ValueError(f"不支持的订阅信号源类型：{source_kind}")
    if not source_ref:
        raise ValueError("请指定要监控的信号、形态或指标 ID。")
    snapshot_code: str = ""
    snapshot_hash: Optional[str] = None
    snapshot_updated_at: Optional[datetime] = None
    snapshot_custom_symbols: Optional[List[str]] = None
    current_source_desc: Optional[Dict[str, Any]] = None
    if source_kind == "builtin_signal":
        spec = get_signal_spec(source_ref)
        if not name_zh:
            name_zh = f"{spec.name_zh} · 自动监控"
    elif source_kind == "pattern_combo":
        keys = [k.strip() for k in source_ref.split(",") if k.strip() in PATTERN_META_BY_KEY]
        if not keys:
            raise ValueError("请至少选择一个合法的 K 线形态键名。")
        source_ref = ",".join(keys)
        if not name_zh:
            name_zh = " + ".join(PATTERN_META_BY_KEY[k]["label_zh"] for k in keys[:2])
    elif source_kind == "strategy_source":
        if not source_ref.isdigit():
            raise ValueError("策略源订阅必须引用已保存的数值策略 ID。")
        db = database.SessionLocal()
        try:
            strategy_source = (
                db.query(EngineStrategySource)
                .filter_by(id=int(source_ref), is_archived=False)
                .first()
            )
            if strategy_source is None:
                raise ValueError(f"未找到已保存的策略源 #{source_ref}")
            if strategy_source.kind != "dsl_cross_section":
                raise ValueError("当前仅支持为已保存的 DSL 条件规则创建扫描与提醒订阅。")
            # 冻结当前策略版本：后续编辑策略源不会让已创建的提醒悄悄改规则。
            snapshot_code = str(strategy_source.source_code or "")
            snapshot_hash = _compile_snapshot_code(snapshot_code)
            snapshot_updated_at = strategy_source.updated_at
            snapshot_custom_symbols = _declared_custom_symbols_of_code(snapshot_code)
            current_source_desc = _describe_strategy_source(strategy_source)
            if not name_zh:
                name_zh = f"{strategy_source.name_zh} · 条件规则提醒"
            if not str(payload.get("universe_ref") or "").strip():
                payload = dict(payload)
                payload["universe_ref"] = strategy_source.universe_ref
        finally:
            db.close()
    elif not name_zh:
        name_zh = f"指标监控 · {source_ref}"

    timeframe = str(payload.get("timeframe") or "1d").strip().lower()
    if timeframe not in VALID_TIMEFRAMES:
        timeframe = "1d"
    universe_ref = str(payload.get("universe_ref") or "group:00｜核心投资池").strip()
    raw_custom_payload = (
        payload.get("custom_symbols")
        if isinstance(payload.get("custom_symbols"), list)
        else []
    )
    raw_custom = (
        snapshot_custom_symbols
        if snapshot_custom_symbols is not None
        else [str(s).strip().upper() for s in raw_custom_payload if str(s).strip()]
    )
    if len(raw_custom) > MAX_SCOPE_LIMIT:
        raise ValueError(
            f"自定义标的数量 {len(raw_custom)} 超出上限 {MAX_SCOPE_LIMIT} 只；请缩小列表或改用自选分组。"
        )
    custom_symbols = list(dict.fromkeys(raw_custom))
    params = dict(payload.get("params") or {})
    channels = [str(c).strip().lower() for c in (payload.get("channels") or ["browser"]) if str(c).strip()]

    scope_mode_raw = payload.get("scope_mode")
    scope_limit_raw = payload.get("scope_limit")
    if scope_mode_raw is None and scope_limit_raw is None and snapshot_code:
        # 规则自己声明的范围优先：提醒扫描的标的集合必须与回测、试算一致。
        scope_mode_raw, scope_limit_raw = _declared_scope_of_code(snapshot_code)
    scope_mode, scope_limit = _normalize_subscription_scope(scope_mode_raw, scope_limit_raw)
    # 创建时就验证范围可执行，避免「创建成功、每次运行都失败」。
    _validate_subscription_scope(
        universe_ref=universe_ref,
        custom_symbols=custom_symbols or None,
        scope_mode=scope_mode,
        scope_limit=scope_limit,
    )

    db = database.SessionLocal()
    try:
        row = EngineSignalSubscription(
            name_zh=name_zh[:120],
            source_kind=source_kind,
            source_ref=source_ref[:160],
            universe_ref=universe_ref[:160],
            custom_symbols_json=json.dumps(custom_symbols, ensure_ascii=False),
            timeframe=timeframe,
            params_json=json.dumps(params, ensure_ascii=False),
            channels_json=json.dumps(channels or ["browser"], ensure_ascii=False),
            status="RUNNING",
            source_code_snapshot=snapshot_code or None,
            source_code_hash=snapshot_hash or None,
            snapshot_source_updated_at=snapshot_updated_at,
            scope_mode=scope_mode,
            scope_limit=scope_limit,
            snapshot_status=(
                SNAPSHOT_STATUS_FROZEN
                if snapshot_code
                else (
                    SNAPSHOT_STATUS_LEGACY_LIVE
                    if source_kind == "strategy_source"
                    else SNAPSHOT_STATUS_NOT_APPLICABLE
                )
            ),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return serialize_subscription(row, current_source=current_source_desc)
    finally:
        db.close()


def update_subscription(sub_id: int, payload: Mapping[str, Any]) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineSignalSubscription).filter_by(id=int(sub_id)).first()
        if row is None:
            raise LookupError(f"未找到信号订阅任务 #{sub_id}")
        refresh_requested = bool(payload.get("refresh_strategy_snapshot"))
        if "name_zh" in payload and str(payload["name_zh"]).strip():
            row.name_zh = str(payload["name_zh"]).strip()[:120]
        if "status" in payload:
            st = str(payload["status"]).strip().upper()
            if st in ("RUNNING", "PAUSED"):
                if st == "RUNNING" and row.status != "RUNNING":
                    row.last_attempt_at = None
                    row.last_run_status = "NEVER_RUN"
                    row.last_error_zh = None
                row.status = st
        if "universe_ref" in payload and str(payload["universe_ref"]).strip():
            row.universe_ref = str(payload["universe_ref"]).strip()[:160]
            row.last_attempt_at = None
        if "timeframe" in payload and str(payload["timeframe"]).strip().lower() in VALID_TIMEFRAMES:
            row.timeframe = str(payload["timeframe"]).strip().lower()
            row.last_attempt_at = None
        if "params" in payload and isinstance(payload["params"], dict):
            row.params_json = json.dumps(payload["params"], ensure_ascii=False)
        if "channels" in payload and isinstance(payload["channels"], list):
            row.channels_json = json.dumps([str(c) for c in payload["channels"]], ensure_ascii=False)
        if not refresh_requested and ("scope_mode" in payload or "scope_limit" in payload):
            # 范围是显式动作：只有用户明确修改才改变扫描标的集合。
            requested_mode = payload.get("scope_mode", row.scope_mode)
            requested_limit = payload.get("scope_limit", row.scope_limit)
            if (
                "scope_mode" not in payload
                and "scope_limit" in payload
                and str(row.scope_mode or "").strip().lower() == SCOPE_MODE_FULL
            ):
                # 全量模式下补一个上限，表示用户要把范围改为限定模式。
                requested_mode = SCOPE_MODE_LIMITED
            if str(requested_mode or "").strip().lower() == SCOPE_MODE_FULL and "scope_limit" not in payload:
                # 切到全量模式时，旧的上限不再适用。
                requested_limit = None
            new_mode, new_limit = _normalize_subscription_scope(
                requested_mode,
                requested_limit,
            )
            _validate_subscription_scope(
                universe_ref=row.universe_ref,
                custom_symbols=_load_json(row.custom_symbols_json, []) or None,
                scope_mode=new_mode,
                scope_limit=new_limit,
            )
            row.scope_mode = new_mode
            row.scope_limit = new_limit
            row.last_attempt_at = None
        if (
            "universe_ref" in payload
            and "scope_mode" not in payload
            and "scope_limit" not in payload
            and not refresh_requested
        ):
            # 换股票池也可能让全量模式超出能力上限。创建/保存时验证，
            # 不能等到下一次定时任务才把任务标成失败。
            current_mode, current_limit = _normalize_subscription_scope(
                row.scope_mode,
                row.scope_limit,
            )
            _validate_subscription_scope(
                universe_ref=row.universe_ref,
                custom_symbols=_load_json(row.custom_symbols_json, []) or None,
                scope_mode=current_mode,
                scope_limit=current_limit,
            )
        # 升级策略快照是显式动作：普通 PATCH 永远不会自动把提醒切到最新策略版本。
        if "refresh_strategy_snapshot" in payload and refresh_requested:
            if row.source_kind != "strategy_source":
                raise ValueError("只有条件规则订阅可以升级策略快照。")
            if not str(row.source_ref or "").isdigit():
                raise ValueError(f"订阅引用的策略源 ID 无效：{row.source_ref}")
            source_row = (
                db.query(EngineStrategySource)
                .filter_by(id=int(row.source_ref), is_archived=False)
                .first()
            )
            if source_row is None:
                raise ValueError(f"未找到可用的策略源 #{row.source_ref}，无法升级快照。")
            if source_row.kind != "dsl_cross_section":
                raise ValueError("当前仅支持 DSL 条件规则的快照升级。")
            new_snapshot_code = str(source_row.source_code or "")
            new_snapshot_hash = _compile_snapshot_code(new_snapshot_code)
            new_snapshot_custom_symbols = _declared_custom_symbols_of_code(new_snapshot_code)
            snapshot_mode, snapshot_limit = _declared_scope_of_code(new_snapshot_code)
            snapshot_mode, snapshot_limit = _normalize_subscription_scope(
                snapshot_mode,
                snapshot_limit,
            )
            snapshot_universe_ref = str(source_row.universe_ref or row.universe_ref)
            snapshot_custom_symbols = (
                new_snapshot_custom_symbols
                if new_snapshot_custom_symbols is not None
                else (_load_json(row.custom_symbols_json, []) or None)
            )
            _validate_subscription_scope(
                universe_ref=snapshot_universe_ref,
                custom_symbols=snapshot_custom_symbols,
                scope_mode=snapshot_mode,
                scope_limit=snapshot_limit,
            )
            # 规则源码、股票池和范围属于同一个不可分割的冻结版本。只升级源码
            # 会让哈希表示新规则、实际提醒却仍按旧范围运行。
            row.universe_ref = snapshot_universe_ref[:160]
            if new_snapshot_custom_symbols is not None:
                row.custom_symbols_json = json.dumps(
                    new_snapshot_custom_symbols,
                    ensure_ascii=False,
                )
            row.scope_mode = snapshot_mode
            row.scope_limit = snapshot_limit
            row.source_code_snapshot = new_snapshot_code
            row.source_code_hash = new_snapshot_hash
            row.snapshot_source_updated_at = source_row.updated_at
            row.snapshot_status = SNAPSHOT_STATUS_FROZEN
            row.last_attempt_at = None
        row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        db.refresh(row)
        current_source_desc: Optional[Dict[str, Any]] = None
        if row.source_kind == "strategy_source" and str(row.source_ref or "").isdigit():
            current_source_desc = _describe_strategy_source(
                db.query(EngineStrategySource).filter_by(id=int(row.source_ref)).first()
            )
        return serialize_subscription(row, current_source=current_source_desc)
    finally:
        db.close()


def delete_subscription(sub_id: int) -> bool:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        deleted = db.query(EngineSignalSubscription).filter_by(id=int(sub_id)).delete()
        db.commit()
        return deleted > 0
    finally:
        db.close()


def _fetch_bars_for_symbols(symbols: Sequence[str], *, period: str = "6mo", interval: str = "1d", max_workers: int = 8) -> Dict[str, List[Dict[str, Any]]]:
    iv = "60m" if interval == "1h" else interval
    out: Dict[str, List[Dict[str, Any]]] = {}

    def _one(sym: str) -> tuple[str, List[Dict[str, Any]]]:
        try:
            bars = gateway.get_bars(
                sym,
                period=period,
                interval=iv,
                closed_only=True,
            ) or []
            return sym, bars
        except Exception as exc:
            logger.debug("Subscription bar fetch failed for %s: %s", sym, exc)
            return sym, []

    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(symbols)))) as pool:
        futs = [pool.submit(_one, s) for s in symbols]
        for fut in as_completed(futs):
            sym, bars = fut.result()
            if bars:
                out[sym] = bars
    return out


def _evaluate_subscription_now(
    sub_id: int,
    *,
    bars_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    max_symbols: int = 40,
) -> Dict[str, Any]:
    """Immediately run a signal-only diagnostic scan for subscription `sub_id` and record hits."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        sub = db.query(EngineSignalSubscription).filter_by(id=int(sub_id)).first()
        if sub is None:
            raise LookupError(f"未找到信号订阅任务 #{sub_id}")
        frozen_code = str(getattr(sub, "source_code_snapshot", None) or "")
        frozen_hash = getattr(sub, "source_code_hash", None)
        current_source_desc = (
            _describe_strategy_source(
                db.query(EngineStrategySource).filter_by(id=int(sub.source_ref)).first()
            )
            if sub.source_kind == "strategy_source" and str(sub.source_ref or "").isdigit()
            else None
        )
        sub_snap = serialize_subscription(sub, current_source=current_source_desc)
    finally:
        db.close()

    custom_syms = sub_snap.get("custom_symbols") or []
    if bars_override is not None:
        # 注入行情只负责提供数据，不能改写订阅已固化的扫描范围。
        override_map = {str(k).strip().upper(): list(v) for k, v in bars_override.items()}
        scope = resolve_universe_scope(
            universe_ref=sub_snap["universe_ref"],
            custom_symbols=custom_syms if custom_syms else None,
            scope_mode=sub_snap.get("scope_mode"),
            scope_limit=sub_snap.get("scope_limit"),
            fallback_mode=SCOPE_MODE_LIMITED,
            fallback_limit=max_symbols,
            ceiling=ALERT_SCOPE_CEILING,
        )
        if not scope.members:
            scope = resolve_universe_scope(
                custom_symbols=list(override_map.keys()),
                scope_mode=SCOPE_MODE_FULL,
                ceiling=max(ALERT_SCOPE_CEILING, len(override_map)),
            )
        in_scope = set(scope.members)
        bars_map = {sym: bars for sym, bars in override_map.items() if sym in in_scope}
    else:
        scope = resolve_universe_scope(
            universe_ref=sub_snap["universe_ref"],
            custom_symbols=custom_syms if custom_syms else None,
            scope_mode=sub_snap.get("scope_mode"),
            scope_limit=sub_snap.get("scope_limit"),
            fallback_mode=SCOPE_MODE_LIMITED,
            fallback_limit=max_symbols,
            ceiling=ALERT_SCOPE_CEILING,
        )
        bars_map = _fetch_bars_for_symbols(
            list(scope.members),
            period="6mo",
            interval=sub_snap["timeframe"],
        )
    symbols = list(scope.members)
    resolved_ref = scope.normalized_ref
    resolved_label = scope.label_zh
    name_map = scope.name_map
    if bars_override is None and not bars_map:
        raise ValueError("本次扫描未取得任何可用行情，已将任务标记为失败而不是空结果成功。")

    triggers: List[Dict[str, Any]] = []
    source_kind = sub_snap["source_kind"]
    source_ref = sub_snap["source_ref"]
    params = sub_snap.get("params") or {}

    if source_kind == "builtin_signal":
        for sym, bars in bars_map.items():
            df = _bars_to_df(bars)
            if len(df) < 35:
                continue
            mask, cfg = evaluate_signal_series(source_ref, df, param_overrides=params if params else None)
            if bool(mask.iloc[-1]):
                triggers.append(
                    {
                        "symbol": sym,
                        "symbol_name": name_map.get(sym, sym),
                        "direction": cfg["direction"],
                        "trigger_price": round(float(df["close"].iloc[-1]), 4),
                        "bar_label": str(df["date"].iloc[-1])[:MAX_BAR_LABEL_LEN],
                        "title_zh": f"{cfg['name_zh']} · {sym}",
                        "reason_zh": cfg["rule_plain_zh"],
                        "invalidation_hint_zh": cfg["invalidation_template_zh"],
                        "metadata": {
                            "effective_params": dict(cfg.get("params") or {}),
                            "signal_config_source": cfg.get("config_source"),
                        },
                    }
                )
    elif source_kind == "pattern_combo":
        keys = [k.strip() for k in source_ref.split(",") if k.strip() in PATTERN_META_BY_KEY]
        mode = str(params.get("match_mode") or "AND").upper()
        labels = " + ".join(PATTERN_META_BY_KEY[k]["label_zh"] for k in keys)
        for sym, bars in bars_map.items():
            df = _bars_to_df(bars)
            if len(df) < 35:
                continue
            mask = evaluate_pattern_combo(df, keys, match_mode=mode)
            if bool(mask.iloc[-1]):
                triggers.append(
                    {
                        "symbol": sym,
                        "symbol_name": name_map.get(sym, sym),
                        "direction": "BUY",
                        "trigger_price": round(float(df["close"].iloc[-1]), 4),
                        "bar_label": str(df["date"].iloc[-1])[:MAX_BAR_LABEL_LEN],
                        "title_zh": f"形态命中：{labels} · {sym}",
                        "reason_zh": f"最新闭合 K 线命中形态组合：{labels}",
                        "invalidation_hint_zh": "跌破触发 K 线最低价或短线支撑均线时失效",
                        "metadata": {
                            "effective_params": {
                                "pattern_keys": keys,
                                "match_mode": mode,
                            }
                        },
                    }
                )
    elif source_kind == "indicator_v2":
        code = None
        tpl = get_library_item("indicator", source_ref)
        if tpl:
            code = tpl["source_code"]
        else:
            db_s = database.SessionLocal()
            try:
                src = db_s.query(EngineStrategySource).filter_by(id=int(source_ref)).first() if source_ref.isdigit() else None
                if src:
                    code = src.source_code
            finally:
                db_s.close()
        if not code:
            raise ValueError(f"未找到指标脚本：{source_ref}")
        for sym, bars in bars_map.items():
            if len(bars) < 35:
                continue
            res = run_indicator_v2(code, bars, param_overrides=params)
            for sig in res.get("latest_signals") or []:
                triggers.append(
                    {
                        "symbol": sym,
                        "symbol_name": name_map.get(sym, sym),
                        "direction": str(sig.get("signal_type") or "WATCH"),
                        "trigger_price": sig.get("price"),
                        "bar_label": str(sig.get("bar_label") or ""),
                        "title_zh": f"{res['name_zh']}：{sig.get('label_zh', '触发')} · {sym}",
                        "reason_zh": str(sig.get("reason_zh") or res["description_zh"]),
                        "invalidation_hint_zh": "仅供观察提醒，不自动下单，请结合止损位复核",
                        "metadata": {
                            "effective_params": dict(params),
                            "rule_code_hash": hashlib.sha256(code.encode("utf-8")).hexdigest(),
                            "rule_version_source": "indicator_code",
                        },
                    }
                )
    elif source_kind == "strategy_source":
        strategy_source_id = int(source_ref) if source_ref.isdigit() else None
        db_s = database.SessionLocal()
        try:
            source_row = (
                db_s.query(EngineStrategySource)
                .filter_by(id=strategy_source_id)
                .first()
                if strategy_source_id is not None
                else None
            )
            if frozen_code:
                # 有快照：只评估冻结版本，策略源被编辑、归档或删除都不会改变提醒规则。
                snapshot_status = SNAPSHOT_STATUS_FROZEN
                rule_version_source = "frozen_snapshot"
                code_to_evaluate = frozen_code
            else:
                # 历史订阅没有快照：保持旧行为，仍按当前策略源评估，并明确标注为未冻结。
                if source_row is None or source_row.is_archived:
                    raise ValueError(f"未找到已保存的策略源 #{source_ref}")
                if source_row.kind != "dsl_cross_section":
                    raise ValueError("当前订阅只支持 DSL 条件规则。")
                snapshot_status = SNAPSHOT_STATUS_LEGACY_LIVE
                rule_version_source = "live_source"
                code_to_evaluate = source_row.source_code
            snapshot = evaluate_dsl_snapshot(
                code_to_evaluate,
                symbols=symbols,
                name_map=name_map,
                bars_map=bars_map,
                universe_ref=resolved_ref,
                universe_label_zh=resolved_label,
                universe_scope=scope.to_dict(),
            )
            source_name_zh = (
                (source_row.name_zh if source_row is not None else "")
                or str(snapshot.get("name_zh") or "")
                or str(sub_snap.get("name_zh") or "")
                or "条件规则"
            )
        finally:
            db_s.close()

        for selected in snapshot.get("selected", []):
            symbol = str(selected.get("symbol") or "").strip().upper()
            if not symbol:
                continue
            rank = int(selected.get("rank") or 0)
            score = selected.get("score")
            target_weight_pct = selected.get("target_weight_pct")
            trigger_price = selected.get("close")
            bar_label = selected.get("bar_label")
            score_text = "—" if score is None else f"{float(score):.4f}"
            weight_text = "—" if target_weight_pct is None else f"{float(target_weight_pct):.2f}%"
            triggers.append(
                {
                    "symbol": symbol,
                    "symbol_name": name_map.get(symbol, symbol),
                    "direction": "BUY",
                    "trigger_price": trigger_price,
                    "bar_label": bar_label,
                    "title_zh": f"{source_name_zh} · {symbol} 入选",
                    "reason_zh": (
                        f"通过入池条件并按综合得分排名第 {rank}，"
                        f"得分 {score_text}，目标权重 {weight_text}。"
                    ),
                    "invalidation_hint_zh": "跌破策略过滤条件、跌出 Top N 或数据缺失时不再触发。",
                    "metadata": {
                        "strategy_source_id": strategy_source_id,
                        "strategy_name_zh": source_name_zh,
                        "code_hash": snapshot.get("code_hash"),
                        "snapshot_status": snapshot_status,
                        "snapshot_code_hash": frozen_hash or None,
                        "rule_version_source": rule_version_source,
                        "effective_params": dict(params),
                        "rank": rank,
                        "score": score,
                        "target_weight_pct": target_weight_pct,
                    },
                }
            )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    missing_bars = [s for s in symbols if s not in bars_map]
    coverage: Dict[str, Any] = {
        "symbols_requested": len(symbols),
        "symbols_with_bars": len(symbols) - len(missing_bars),
        "symbols_missing_bars": len(missing_bars),
        "symbols_missing_bars_sample": missing_bars[:20],
    }
    if source_kind == "strategy_source":
        # 条件规则额外区分预热不足与真实零命中，避免把数据缺口说成「没有命中」。
        snapshot_coverage = (snapshot or {}).get("coverage") or {}
        coverage.update(
            {
                "symbols_warmup_insufficient": int(snapshot_coverage.get("symbols_warmup_insufficient") or 0),
                "symbols_evaluated": int(snapshot_coverage.get("symbols_evaluated") or 0),
                "result_status": (snapshot or {}).get("result_status"),
                "result_status_zh": (snapshot or {}).get("result_status_zh"),
                "zero_hit_reason_zh": (snapshot or {}).get("zero_hit_reason_zh"),
            }
        )
    summary_zh = (
        f"扫描 {resolved_label}：请求 {len(symbols)} 只，取得行情 {len(bars_map)} 只，"
        f"最新闭合 K 线命中 {len(triggers)} 条信号（纯信号提醒，不自动下单）。"
    )

    db2 = database.SessionLocal()
    saved_logs: List[Dict[str, Any]] = []
    try:
        sub_row = db2.query(EngineSignalSubscription).filter_by(id=int(sub_id)).first()
        for trig in triggers:
            trigger_metadata = (
                dict(trig.get("metadata"))
                if isinstance(trig.get("metadata"), Mapping)
                else {}
            )
            effective_params = (
                dict(trigger_metadata.get("effective_params"))
                if isinstance(trigger_metadata.get("effective_params"), Mapping)
                else dict(params)
            )
            rule_code_hash = str(
                trigger_metadata.get("code_hash")
                or trigger_metadata.get("rule_code_hash")
                or ""
            ).strip()
            rule_version_hash = _trigger_rule_identity(
                source_kind,
                source_ref,
                effective_params=effective_params,
                rule_code_hash=rule_code_hash,
                universe_ref=resolved_ref,
                scope_id=scope.scope_id,
                scope_mode=scope.scope_mode,
                scope_limit=scope.requested_limit,
                members_hash=scope.members_hash,
            )
            trigger_metadata.update(
                {
                    "universe_ref": resolved_ref,
                    "scope_id": scope.scope_id,
                    "scope_mode": scope.scope_mode,
                    "scope_limit": scope.requested_limit,
                    "members_hash": scope.members_hash,
                    "effective_params": effective_params,
                    "rule_code_hash": rule_code_hash or None,
                    "rule_version_hash": rule_version_hash,
                }
            )
            dedupe_key = _trigger_dedupe_key(
                int(sub_id),
                source_kind,
                source_ref,
                str(trig["symbol"]),
                trig.get("bar_label"),
                rule_version_hash,
            )
            log_row = EngineSignalTriggerLog(
                subscription_id=int(sub_id),
                source_kind=source_kind,
                source_ref=source_ref,
                symbol=trig["symbol"],
                symbol_name=trig["symbol_name"],
                direction=trig["direction"],
                trigger_price=trig["trigger_price"],
                bar_label=trig["bar_label"],
                dedupe_key=dedupe_key,
                title_zh=trig["title_zh"],
                reason_zh=trig["reason_zh"],
                invalidation_hint_zh=trig["invalidation_hint_zh"],
                metadata_json=json.dumps(
                    trigger_metadata,
                    ensure_ascii=False,
                ),
            )
            try:
                # A savepoint keeps PostgreSQL healthy after a concurrent worker wins the
                # unique-key race. The loser treats the event as an already-recorded trigger.
                with db2.begin_nested():
                    db2.add(log_row)
                    db2.flush()
            except IntegrityError:
                continue
            saved_logs.append(serialize_trigger_log(log_row))
        if sub_row is not None:
            added_count = len(saved_logs)
            duplicate_count = max(0, len(triggers) - added_count)
            sub_row.total_runs = int(sub_row.total_runs or 0) + 1
            sub_row.total_triggers = int(sub_row.total_triggers or 0) + added_count
            sub_row.last_evaluated_at = now
            sub_row.last_attempt_at = now
            sub_row.last_success_at = now
            sub_row.last_run_status = "SUCCEEDED"
            sub_row.last_error_zh = None
            sub_row.consecutive_failures = 0
            sub_row.last_summary_zh = (
                f"扫描 {resolved_label} 共 {len(bars_map)} 只标的，命中 {len(triggers)} 条信号；"
                f"新增 {added_count} 条、同一闭合 K 线已记录 {duplicate_count} 条（纯信号提醒，不自动下单）。"
            )
        db2.commit()
        if sub_row is not None:
            db2.refresh(sub_row)
            sub_snap = serialize_subscription(sub_row)
    finally:
        db2.close()

    return {
        "subscription": sub_snap,
        "universe_ref": resolved_ref,
        "universe_label_zh": resolved_label,
        "universe_scope": scope.to_dict(),
        "coverage": coverage,
        "symbols_scanned": len(bars_map),
        "triggered_count": len(triggers),
        "new_trigger_count": len(saved_logs),
        "duplicate_trigger_count": max(0, len(triggers) - len(saved_logs)),
        "triggers": saved_logs,
        "summary_plain_zh": sub_snap.get("last_summary_zh") or summary_zh,
    }


def evaluate_subscription_now(
    sub_id: int,
    *,
    bars_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    max_symbols: int = 40,
) -> Dict[str, Any]:
    """Run one scan while persisting attempt, success and failure observability."""
    database.ensure_engine_tables()
    _mark_subscription_attempt(sub_id)
    try:
        return _evaluate_subscription_now(
            sub_id,
            bars_override=bars_override,
            max_symbols=max_symbols,
        )
    except Exception as exc:
        _mark_subscription_failure(sub_id, exc)
        raise


def run_due_subscriptions(
    *,
    now: Optional[datetime] = None,
    max_subscriptions: int = 8,
) -> Dict[str, Any]:
    """Run a bounded batch of due, running subscriptions for the server-side cron.

    Each subscription is evaluated through ``evaluate_subscription_now``, which uses
    the same evaluator and the same closed-bar contract as the manual test button.
    Same-bar trigger logs are deduplicated, so repeated scheduler ticks cannot turn
    one closed-bar event into repeated alerts.
    """
    database.ensure_engine_tables()
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    cutoff_by_timeframe = {
        timeframe: now_utc - pd.Timedelta(seconds=seconds)
        for timeframe, seconds in DUE_INTERVAL_SECONDS.items()
    }

    db = database.SessionLocal()
    try:
        candidates = (
            db.query(EngineSignalSubscription)
            .filter(EngineSignalSubscription.status == "RUNNING")
            .order_by(EngineSignalSubscription.last_evaluated_at.asc(), EngineSignalSubscription.id.asc())
            .all()
        )
        due_ids: List[int] = []
        for row in candidates:
            last_attempt = getattr(row, "last_attempt_at", None) or row.last_evaluated_at
            if last_attempt is not None and last_attempt.tzinfo is None:
                last_attempt = last_attempt.replace(tzinfo=timezone.utc)
            cutoff = cutoff_by_timeframe.get(row.timeframe, cutoff_by_timeframe["1d"])
            if last_attempt is None or last_attempt <= cutoff:
                due_ids.append(int(row.id))
    finally:
        db.close()

    selected_ids = due_ids[: max(1, min(int(max_subscriptions), 32))]
    results: List[Dict[str, Any]] = []
    total_new_triggers = 0
    errors: List[Dict[str, Any]] = []
    for subscription_id in selected_ids:
        try:
            result = evaluate_subscription_now(subscription_id)
            new_count = int(result.get("new_trigger_count") or 0)
            total_new_triggers += new_count
            results.append(
                {
                    "subscription_id": subscription_id,
                    "ok": True,
                    "symbols_scanned": int(result.get("symbols_scanned") or 0),
                    "triggered_count": int(result.get("triggered_count") or 0),
                    "new_trigger_count": new_count,
                }
            )
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"[:240]
            errors.append({"subscription_id": subscription_id, "error": message})
            results.append({"subscription_id": subscription_id, "ok": False, "error": message})

    return {
        "ok": len(errors) == 0,
        "running_count": len(candidates),
        "due_count": len(due_ids),
        "processed_count": len(selected_ids),
        "truncated": len(due_ids) > len(selected_ids),
        "total_new_triggers": total_new_triggers,
        "errors": errors,
        "results": results,
    }


__all__ = [
    "VALID_SOURCE_KINDS",
    "VALID_TIMEFRAMES",
    "create_subscription",
    "delete_subscription",
    "evaluate_subscription_now",
    "list_subscriptions",
    "list_trigger_logs",
    "run_due_subscriptions",
    "serialize_subscription",
    "serialize_trigger_log",
    "update_subscription",
]
