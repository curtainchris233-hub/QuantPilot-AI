"""Signal-Only Indicator / Pattern / Builtin-Signal Alert Subscriptions (`v5.0`).

Inspired by QuantDinger's IndicatorSignalAlertService (Apache-2.0):
- Users bind any built-in signal, 36-pattern combo, or Indicator V2 template to a
  single symbol, custom list, or any of the 19 Longbridge Watchlist Groups.
- Supports CRUD, pause/resume, immediate diagnostic test (`evaluate_subscription_now`),
  and immutable trigger logging (`EngineSignalTriggerLog`).
- Strictly SIGNAL-ONLY: never accesses broker credentials and never places live orders.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd

import database
from data_gateway.gateway import gateway
from engine.sandbox_runner import run_indicator_v2
from engine.signals.pattern_matrix import PATTERN_META_BY_KEY, evaluate_pattern_combo
from engine.signals.signal_backtester import _bars_to_df
from engine.signals.signal_registry import evaluate_signal_series, get_signal_spec
from engine.universe_resolver import resolve_universe
from library.catalog import get_library_item
from models.engine_models import EngineSignalSubscription, EngineSignalTriggerLog, EngineStrategySource

logger = logging.getLogger(__name__)

VALID_SOURCE_KINDS = ("builtin_signal", "pattern_combo", "indicator_v2", "strategy_source")
VALID_TIMEFRAMES = ("15m", "60m", "1h", "1d")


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


def serialize_subscription(row: EngineSignalSubscription) -> Dict[str, Any]:
    return {
        "id": row.id,
        "name_zh": row.name_zh,
        "source_kind": row.source_kind,
        "source_ref": row.source_ref,
        "universe_ref": row.universe_ref,
        "custom_symbols": _load_json(row.custom_symbols_json, []),
        "timeframe": row.timeframe,
        "params": _load_json(row.params_json, {}),
        "channels": _load_json(row.channels_json, ["browser"]),
        "status": row.status,
        "total_runs": int(row.total_runs or 0),
        "total_triggers": int(row.total_triggers or 0),
        "last_evaluated_at": _iso_utc(row.last_evaluated_at),
        "last_summary_zh": row.last_summary_zh,
        "created_at": _iso_utc(row.created_at),
        "updated_at": _iso_utc(row.updated_at),
    }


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
        return {
            "count": len(rows),
            "running_count": sum(1 for r in rows if r.status == "RUNNING"),
            "subscriptions": [serialize_subscription(r) for r in rows],
            "recent_triggers": [serialize_trigger_log(lg) for lg in logs],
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
    elif not name_zh:
        name_zh = f"指标监控 · {source_ref}"

    timeframe = str(payload.get("timeframe") or "1d").strip().lower()
    if timeframe not in VALID_TIMEFRAMES:
        timeframe = "1d"
    universe_ref = str(payload.get("universe_ref") or "group:00｜核心投资池").strip()
    custom_symbols = [str(s).strip().upper() for s in (payload.get("custom_symbols") or []) if str(s).strip()][:40]
    params = dict(payload.get("params") or {})
    channels = [str(c).strip().lower() for c in (payload.get("channels") or ["browser"]) if str(c).strip()]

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
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return serialize_subscription(row)
    finally:
        db.close()


def update_subscription(sub_id: int, payload: Mapping[str, Any]) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineSignalSubscription).filter_by(id=int(sub_id)).first()
        if row is None:
            raise LookupError(f"未找到信号订阅任务 #{sub_id}")
        if "name_zh" in payload and str(payload["name_zh"]).strip():
            row.name_zh = str(payload["name_zh"]).strip()[:120]
        if "status" in payload:
            st = str(payload["status"]).strip().upper()
            if st in ("RUNNING", "PAUSED"):
                row.status = st
        if "universe_ref" in payload and str(payload["universe_ref"]).strip():
            row.universe_ref = str(payload["universe_ref"]).strip()[:160]
        if "timeframe" in payload and str(payload["timeframe"]).strip().lower() in VALID_TIMEFRAMES:
            row.timeframe = str(payload["timeframe"]).strip().lower()
        if "params" in payload and isinstance(payload["params"], dict):
            row.params_json = json.dumps(payload["params"], ensure_ascii=False)
        if "channels" in payload and isinstance(payload["channels"], list):
            row.channels_json = json.dumps([str(c) for c in payload["channels"]], ensure_ascii=False)
        row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        db.refresh(row)
        return serialize_subscription(row)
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
            bars = gateway.get_bars(sym, period=period, interval=iv) or []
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


def evaluate_subscription_now(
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
        sub_snap = serialize_subscription(sub)
    finally:
        db.close()

    custom_syms = sub_snap.get("custom_symbols") or []
    symbols, resolved_ref, resolved_label, name_map = resolve_universe(
        universe_ref=sub_snap["universe_ref"],
        custom_symbols=custom_syms if custom_syms else None,
        max_symbols=max_symbols,
    )
    if bars_override is not None:
        bars_map = {k: list(v) for k, v in bars_override.items()}
        symbols = list(bars_map.keys())
    else:
        bars_map = _fetch_bars_for_symbols(symbols, period="6mo", interval=sub_snap["timeframe"])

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
                        "bar_label": str(df["date"].iloc[-1])[:16],
                        "title_zh": f"{cfg['name_zh']} · {sym}",
                        "reason_zh": cfg["rule_plain_zh"],
                        "invalidation_hint_zh": cfg["invalidation_template_zh"],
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
                        "bar_label": str(df["date"].iloc[-1])[:16],
                        "title_zh": f"形态命中：{labels} · {sym}",
                        "reason_zh": f"最新闭合 K 线命中形态组合：{labels}",
                        "invalidation_hint_zh": "跌破触发 K 线最低价或短线支撑均线时失效",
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
                    }
                )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    summary_zh = (
        f"扫描 {resolved_label} 共 {len(bars_map)} 只标的，最新闭合 K 线命中 {len(triggers)} 条信号（纯信号提醒，不自动下单）。"
    )

    db2 = database.SessionLocal()
    saved_logs: List[Dict[str, Any]] = []
    try:
        sub_row = db2.query(EngineSignalSubscription).filter_by(id=int(sub_id)).first()
        if sub_row is not None:
            sub_row.total_runs = int(sub_row.total_runs or 0) + 1
            sub_row.total_triggers = int(sub_row.total_triggers or 0) + len(triggers)
            sub_row.last_evaluated_at = now
            sub_row.last_summary_zh = summary_zh
        for trig in triggers:
            log_row = EngineSignalTriggerLog(
                subscription_id=int(sub_id),
                source_kind=source_kind,
                source_ref=source_ref,
                symbol=trig["symbol"],
                symbol_name=trig["symbol_name"],
                direction=trig["direction"],
                trigger_price=trig["trigger_price"],
                bar_label=trig["bar_label"],
                title_zh=trig["title_zh"],
                reason_zh=trig["reason_zh"],
                invalidation_hint_zh=trig["invalidation_hint_zh"],
                metadata_json=json.dumps({"universe_ref": resolved_ref}, ensure_ascii=False),
            )
            db2.add(log_row)
            db2.flush()
            saved_logs.append(serialize_trigger_log(log_row))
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
        "symbols_scanned": len(bars_map),
        "triggered_count": len(triggers),
        "triggers": saved_logs,
        "summary_plain_zh": summary_zh,
    }
