"""Autonomous Multi-Symbol Trading Bot Runner (Phase C).

Orchestrates the deterministic end-to-end trading pipeline:
  Market Bars (closed_bars_only)
    -> Deterministic Signal (Chanlun Resonance or Causal Strategy)
    -> AI Black-Swan & Devil's Advocate Veto Filter (ALLOW / REDUCE_HALF / VETO_BLOCK)
    -> Hard RiskGuard & 3-Tier Safety Mode (READ_ONLY_PAPER / SEMI_AUTO / LIVE_AUTO)
    -> Unified BrokerAdapter Execution + Entry Snapshot & Run Audit Logging

Safety invariants:
- Kill-Switch activation immediately halts all RUNNING bots into `HALTED_BY_RISK`.
- Dry-Run mode executes the exact signal + Veto + RiskGuard evaluation pipeline without
  creating orders or mutating account balances.
- Deterministic `client_order_id` per `(bot_id, symbol, bar_label, side)` guarantees
  idempotency across scheduler retries.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd

from backtest.strategies import get_available_strategies
from data_gateway.gateway import gateway
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_bot_tables, ensure_trading_tables
from models.bot import BotRunLog, TradingBot
from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder, RiskPolicy
from trading.ai_veto import VALID_FAIL_SAFE_MODES, evaluate_trade_veto
from trading.brokers.base import OrderRequest
from trading.execution_service import (
    _ensure_defaults,
    _load_account_risk_context,
    _serialize_policy,
    submit_order_intent,
)
from trading.protections import evaluate_protections
from trading.quantizer import quantize_order_price, quantize_order_quantity
from trading.risk_guard import RiskGuard

logger = logging.getLogger(__name__)

VALID_BOT_STATUSES = ("PAUSED", "RUNNING", "HALTED_BY_RISK")


def _utcnow_naive() -> datetime:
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


def _available_bot_strategy_catalog() -> Dict[str, Dict[str, Any]]:
    catalog: Dict[str, Dict[str, Any]] = {
        "chanlun_resonance": {
            "id": "chanlun_resonance",
            "name": "缠论三周期共振计划 (Chanlun Multi-TF Resonance)",
            "description": "结合周线/日线/60m 缠论中枢共振与结构化止损止盈位，仅在顺势结构买点触发。",
        }
    }
    for sid, meta in get_available_strategies().items():
        catalog[sid] = {
            "id": sid,
            "name": meta["name"],
            "description": meta["description"],
        }
    return catalog


def _parse_symbols_input(raw: Any) -> List[str]:
    if isinstance(raw, list):
        tokens = [str(s).strip().upper() for s in raw if str(s).strip()]
    elif isinstance(raw, str):
        tokens = [s.strip().upper() for s in re.split(r"[,;\s]+", raw) if s.strip()]
    else:
        tokens = []
    out: List[str] = []
    seen = set()
    for t in tokens:
        ident = resolve_symbol_identity(t)
        canon = ident["canonical"]
        if canon not in seen:
            seen.add(canon)
            out.append(canon)
    return out


def _serialize_run_log(log: BotRunLog) -> Dict[str, Any]:
    return {
        "id": log.id,
        "bot_id": log.bot_id,
        "dry_run": bool(log.dry_run),
        "status": log.status,
        "symbols_scanned": int(log.symbols_scanned or 0),
        "signals_detected": int(log.signals_detected or 0),
        "veto_blocked": int(log.veto_blocked or 0),
        "orders_submitted": int(log.orders_submitted or 0),
        "summary": log.summary,
        "details": _parse_json(log.details_json, []),
        "created_at": _iso_utc(log.created_at),
    }


def _verify_live_bot_strategy_admission(
    db,
    acct: BrokerAccount,
    strategy_id: str,
    strategy_version_id: Optional[int],
    *,
    approval_id: Optional[int] = None,
    symbols: Optional[List[str]] = None,
    risk_per_trade_pct: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Hard M4 gate: LIVE broker accounts require BOTH `APPROVED_LIVE` AND an active `StrategyApproval`."""
    if str(getattr(acct, "environment", "") or "").upper() != "LIVE":
        return None
    from strategy_lab.registry import verify_strategy_live_approval

    return verify_strategy_live_approval(
        db,
        account_id=int(acct.id),
        account_environment=acct.environment,
        strategy_id=strategy_id,
        strategy_version_id=strategy_version_id,
        approval_id=approval_id,
        symbols=symbols,
        risk_per_trade_pct=risk_per_trade_pct,
    )


def _serialize_bot(
    bot: TradingBot,
    account: Optional[BrokerAccount] = None,
    logs: Optional[List[BotRunLog]] = None,
) -> Dict[str, Any]:
    catalog = _available_bot_strategy_catalog()
    strat_meta = catalog.get(bot.strategy_id) or {"name": bot.strategy_id}
    out = {
        "id": bot.id,
        "name": bot.name,
        "account_id": bot.account_id,
        "account_name": account.name if account else f"账户 #{bot.account_id}",
        "broker": account.broker if account else None,
        "environment": account.environment if account else None,
        "access_mode": account.access_mode if account else None,
        "strategy_id": bot.strategy_id,
        "strategy_version_id": getattr(bot, "strategy_version_id", None),
        "approval_id": getattr(bot, "approval_id", None),
        "strategy_params": _parse_json(getattr(bot, "strategy_params_json", "{}"), {}),
        "strategy_name": strat_meta["name"],
        "symbols": _parse_json(bot.symbols_json, []),
        "interval": bot.interval,
        "risk_per_trade_pct": float(bot.risk_per_trade_pct),
        "stop_loss_pct": float(bot.stop_loss_pct),
        "take_profit_pct": float(bot.take_profit_pct),
        "cooldown_bars": int(bot.cooldown_bars),
        "closed_bars_only": bool(bot.closed_bars_only),
        "enable_ai_veto": bool(bot.enable_ai_veto),
        "enforce_trade_laws": bool(getattr(bot, "enforce_trade_laws", True)),
        "veto_fail_safe_mode": bot.veto_fail_safe_mode,
        "status": bot.status,
        "halt_reason": bot.halt_reason,
        "is_archived": bool(getattr(bot, "is_archived", False)),
        "archived_at": _iso_utc(getattr(bot, "archived_at", None)),
        "total_runs": int(bot.total_runs or 0),
        "total_signals": int(bot.total_signals or 0),
        "total_orders": int(bot.total_orders or 0),
        "total_veto_blocks": int(bot.total_veto_blocks or 0),
        "last_run_at": _iso_utc(bot.last_run_at),
        "last_run_summary": bot.last_run_summary,
        "created_at": _iso_utc(bot.created_at),
        "updated_at": _iso_utc(bot.updated_at),
    }
    if logs is not None:
        out["recent_logs"] = [_serialize_run_log(lg) for lg in logs]
    return out


def list_trading_bots(*, include_archived: bool = False) -> Dict[str, Any]:
    ensure_trading_tables()
    ensure_bot_tables()
    db = SessionLocal()
    try:
        _ensure_defaults(db)
        all_bots = db.query(TradingBot).order_by(TradingBot.id.desc()).all()
        bots = all_bots if include_archived else [b for b in all_bots if not getattr(b, "is_archived", False)]
        acct_map = {a.id: a for a in db.query(BrokerAccount).all()}
        serialized = [_serialize_bot(b, acct_map.get(b.account_id)) for b in bots]
        return {
            "count": len(serialized),
            "archived_count": sum(1 for b in all_bots if getattr(b, "is_archived", False)),
            "running_count": sum(1 for b in serialized if b["status"] == "RUNNING"),
            "halted_count": sum(1 for b in serialized if b["status"] == "HALTED_BY_RISK"),
            "total_veto_blocks": sum(b["total_veto_blocks"] for b in serialized),
            "total_signals": sum(b["total_signals"] for b in serialized),
            "strategies": list(_available_bot_strategy_catalog().values()),
            "bots": serialized,
        }
    finally:
        db.close()


def create_trading_bot(payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_trading_tables()
    ensure_bot_tables()
    catalog = _available_bot_strategy_catalog()

    strategy_id = str(payload.get("strategy_id") or "chanlun_structure").strip()
    if strategy_id not in catalog:
        raise ValueError(f"不支持的机器人策略：{strategy_id}")

    symbols = _parse_symbols_input(payload.get("symbols"))
    if not symbols:
        raise ValueError("请至少提供一个合法的监控标的（如 BTC-USDT、NVDA、0700.HK）。")
    if len(symbols) > 20:
        raise ValueError("单个机器人最多监控 20 个标的。")

    interval = str(payload.get("interval") or "1d").strip().lower()
    if interval not in ("1d", "60m"):
        raise ValueError("机器人周期仅支持 1d 或 60m。")

    risk_pct = float(payload.get("risk_per_trade_pct") if payload.get("risk_per_trade_pct") is not None else 1.0)
    if not (0.1 <= risk_pct <= 5.0):
        raise ValueError("单笔风险比例（risk_per_trade_pct）必须在 0.1% ~ 5.0% 之间。")

    stop_loss_pct = float(payload.get("stop_loss_pct") if payload.get("stop_loss_pct") is not None else 0.06)
    take_profit_pct = float(payload.get("take_profit_pct") if payload.get("take_profit_pct") is not None else 0.15)
    if not (0.005 <= stop_loss_pct <= 0.5):
        raise ValueError("止损比例（stop_loss_pct）需在 0.5% ~ 50% 之间。")
    if not (0.01 <= take_profit_pct <= 2.0):
        raise ValueError("止盈比例（take_profit_pct）需在 1% ~ 200% 之间。")

    cooldown_bars = max(0, min(int(payload.get("cooldown_bars") if payload.get("cooldown_bars") is not None else 2), 30))
    closed_bars_only = bool(payload.get("closed_bars_only", True))
    enable_ai_veto = bool(payload.get("enable_ai_veto", True))
    explicit_laws = payload.get("enforce_trade_laws")
    fail_safe = str(payload.get("veto_fail_safe_mode") or "DETERMINISTIC_ONLY").strip().upper()
    if fail_safe not in VALID_FAIL_SAFE_MODES:
        fail_safe = "DETERMINISTIC_ONLY"

    init_status = str(payload.get("status") or "PAUSED").strip().upper()
    if init_status not in ("PAUSED", "RUNNING"):
        init_status = "PAUSED"

    strat_params = payload.get("strategy_params") or {}
    if not isinstance(strat_params, dict):
        strat_params = {}
    ver_id_raw = payload.get("strategy_version_id")
    ver_id: Optional[int] = int(ver_id_raw) if ver_id_raw not in (None, "") else None
    appr_id_raw = payload.get("approval_id")
    appr_id: Optional[int] = int(appr_id_raw) if appr_id_raw not in (None, "") else None
    if ver_id is None and strategy_id in get_available_strategies():
        try:
            from strategy_lab.registry import get_or_create_strategy_version

            ver = get_or_create_strategy_version(
                strategy_id,
                params=strat_params,
                timeframe=interval,
                target_symbol=symbols[0],
            )
            ver_id = ver["id"]
        except Exception:
            ver_id = None

    db = SessionLocal()
    try:
        default_acct, _ = _ensure_defaults(db)
        account_id = payload.get("account_id")
        if account_id not in (None, ""):
            acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
            if acct is None:
                raise LookupError("指定的绑定交易账户不存在。")
        else:
            acct = default_acct

        is_live_acct = str(getattr(acct, "environment", "") or "").upper() == "LIVE"
        enforce_trade_laws = bool(explicit_laws) if explicit_laws is not None else is_live_acct

        # Non-bypassable Stage 12 + M4 StrategyApproval check on LIVE capital accounts
        appr_meta = _verify_live_bot_strategy_admission(
            db,
            acct,
            strategy_id,
            ver_id,
            approval_id=appr_id,
            symbols=symbols,
            risk_per_trade_pct=risk_pct,
        )
        if appr_meta and appr_id is None:
            appr_id = int(appr_meta["id"])
            ver_id = int(appr_meta["strategy_version_id"])

        name = str(payload.get("name") or "").strip()
        if not name:
            short_strat = catalog[strategy_id]["name"].split("(")[0].strip()
            name = f"{short_strat} · {', '.join(symbols[:2])}{'等' if len(symbols) > 2 else ''}"

        bot = TradingBot(
            name=name[:120],
            account_id=acct.id,
            strategy_id=strategy_id,
            strategy_version_id=ver_id,
            approval_id=appr_id,
            strategy_params_json=json.dumps(strat_params, ensure_ascii=False),
            symbols_json=json.dumps(symbols, ensure_ascii=False),
            interval=interval,
            risk_per_trade_pct=risk_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            cooldown_bars=cooldown_bars,
            closed_bars_only=closed_bars_only,
            enable_ai_veto=enable_ai_veto,
            enforce_trade_laws=enforce_trade_laws,
            veto_fail_safe_mode=fail_safe,
            status=init_status,
        )
        db.add(bot)
        db.commit()
        db.refresh(bot)
        return _serialize_bot(bot, acct, logs=[])
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_trading_bot_detail(bot_id: int) -> Dict[str, Any]:
    ensure_trading_tables()
    ensure_bot_tables()
    db = SessionLocal()
    try:
        bot = db.query(TradingBot).filter_by(id=bot_id).first()
        if bot is None:
            raise LookupError("交易机器人不存在。")
        acct = db.query(BrokerAccount).filter_by(id=bot.account_id).first()
        logs = (
            db.query(BotRunLog)
            .filter_by(bot_id=bot.id)
            .order_by(BotRunLog.id.desc())
            .limit(20)
            .all()
        )
        return _serialize_bot(bot, acct, logs=logs)
    finally:
        db.close()


def update_trading_bot(bot_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_trading_tables()
    ensure_bot_tables()
    db = SessionLocal()
    try:
        _, policy = _ensure_defaults(db)
        bot = db.query(TradingBot).filter_by(id=bot_id).first()
        if bot is None:
            raise LookupError("交易机器人不存在。")
        acct = db.query(BrokerAccount).filter_by(id=bot.account_id).first()

        if "approval_id" in payload:
            bot.approval_id = int(payload["approval_id"]) if payload["approval_id"] not in (None, "") else None
        if "enforce_trade_laws" in payload and payload["enforce_trade_laws"] is not None:
            bot.enforce_trade_laws = bool(payload["enforce_trade_laws"])
        if "symbols" in payload and payload["symbols"] is not None:
            syms = _parse_symbols_input(payload["symbols"])
            if not syms:
                raise ValueError("监控标的列表不能为空。")
            bot.symbols_json = json.dumps(syms, ensure_ascii=False)
        if "risk_per_trade_pct" in payload and payload["risk_per_trade_pct"] is not None:
            rp = float(payload["risk_per_trade_pct"])
            if not (0.1 <= rp <= 5.0):
                raise ValueError("单笔风险比例须在 0.1% ~ 5.0% 之间。")
            bot.risk_per_trade_pct = rp

        if "status" in payload and payload["status"] is not None:
            nxt = str(payload["status"]).strip().upper()
            if nxt not in ("PAUSED", "RUNNING"):
                raise ValueError("机器人状态仅支持切换为 RUNNING 或 PAUSED。")
            if nxt == "RUNNING" and policy.kill_switch_active:
                raise ValueError("全局 Kill-Switch 急停锁定中，请先解除急停后再恢复机器人运行。")
            if nxt == "RUNNING" and acct is not None:
                appr_meta = _verify_live_bot_strategy_admission(
                    db,
                    acct,
                    bot.strategy_id,
                    getattr(bot, "strategy_version_id", None),
                    approval_id=getattr(bot, "approval_id", None),
                    symbols=_parse_json(bot.symbols_json, []),
                    risk_per_trade_pct=float(bot.risk_per_trade_pct),
                )
                if appr_meta and getattr(bot, "approval_id", None) is None:
                    bot.approval_id = int(appr_meta["id"])
            bot.status = nxt
            if nxt == "RUNNING":
                bot.halt_reason = None
                bot.is_archived = False

        if "name" in payload and str(payload["name"]).strip():
            bot.name = str(payload["name"]).strip()[:120]
        if "enable_ai_veto" in payload and payload["enable_ai_veto"] is not None:
            bot.enable_ai_veto = bool(payload["enable_ai_veto"])
        if "veto_fail_safe_mode" in payload and payload["veto_fail_safe_mode"]:
            fs = str(payload["veto_fail_safe_mode"]).strip().upper()
            if fs in VALID_FAIL_SAFE_MODES:
                bot.veto_fail_safe_mode = fs

        db.commit()
        db.refresh(bot)
        return _serialize_bot(bot, acct)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def delete_trading_bot(bot_id: int) -> Dict[str, Any]:
    """Append-only soft archive: hides bot from active list while preserving 100% of BotRunLog audit rows."""
    ensure_bot_tables()
    db = SessionLocal()
    try:
        bot = db.query(TradingBot).filter_by(id=bot_id).first()
        if bot is None:
            raise LookupError("交易机器人不存在。")
        bot.is_archived = True
        bot.archived_at = _utcnow_naive()
        bot.status = "ARCHIVED"
        db.commit()
        return {
            "deleted": True,
            "archived": True,
            "preserved_in_ledger": True,
            "bot_id": bot_id,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def halt_all_running_bots(reason: str) -> int:
    """Transition all RUNNING bots to HALTED_BY_RISK (invoked by Kill-Switch)."""
    ensure_bot_tables()
    db = SessionLocal()
    try:
        running = db.query(TradingBot).filter_by(status="RUNNING").all()
        for b in running:
            b.status = "HALTED_BY_RISK"
            b.halt_reason = (reason or "全局 Kill-Switch 急停触发")[:300]
        db.commit()
        return len(running)
    except Exception:
        db.rollback()
        return 0
    finally:
        db.close()


def _fetch_closed_bars_df(symbol: str, interval: str, closed_bars_only: bool, force_refresh: bool) -> pd.DataFrame:
    """Fetch OHLCV DataFrame for a symbol and trim trailing forming bar if closed_bars_only."""
    bars: List[Dict[str, Any]] = []
    if interval == "60m":
        try:
            bars, _ = gateway.get_trend_bars(symbol, interval="60m", force_refresh=force_refresh)
        except Exception:
            bars = []
    if not bars:
        try:
            bars, _ = gateway.get_trend_bars(symbol, interval="1d", force_refresh=force_refresh)
        except Exception:
            bars = []
    if not bars:
        try:
            bars = gateway.get_historical_bars(symbol, period="1y") or []
        except Exception:
            bars = []
    if not bars:
        return pd.DataFrame()

    rows = []
    for b in bars:
        lbl = str(b.get("label") or b.get("date") or b.get("time") or "")
        c = float(b.get("close") or 0.0)
        if c <= 0:
            continue
        rows.append(
            {
                "date": lbl,
                "open": float(b.get("open") or c),
                "high": float(b.get("high") or c),
                "low": float(b.get("low") or c),
                "close": c,
                "volume": float(b.get("volume") or 0.0),
            }
        )
    if closed_bars_only and bars and any("is_closed" in b for b in bars):
        rows = [
            {
                "date": str(b.get("label") or b.get("date") or b.get("time") or ""),
                "open": float(b.get("open") or float(b["close"])),
                "high": float(b.get("high") or float(b["close"])),
                "low": float(b.get("low") or float(b["close"])),
                "close": float(b["close"]),
                "volume": float(b.get("volume") or 0.0),
            }
            for b in bars
            if float(b.get("close") or 0.0) > 0 and b.get("is_closed", True)
        ]
    elif closed_bars_only and len(rows) > 30:
        rows = rows[:-1]
    df = pd.DataFrame(rows)
    from strategy_lab.indicators import normalize_market_code, periods_per_year_for

    mkt_code = normalize_market_code(symbol)
    df.attrs["market"] = mkt_code
    df.attrs["interval"] = interval
    df.attrs["periods_per_year"] = periods_per_year_for(mkt_code, interval)
    return df


def _evaluate_symbol_signal(
    symbol: str,
    bot: TradingBot,
    force_refresh: bool,
) -> Dict[str, Any]:
    """Compute strictly causal signal, reference price, stop-loss, take-profit, and entry snapshot."""
    if bot.strategy_id == "chanlun_resonance":
        from trend.service import analyze_symbol_trend

        analysis = analyze_symbol_trend(symbol, interval=bot.interval, force_refresh=force_refresh)
        plan = analysis.get("plan") or {}
        resonance = analysis.get("resonance") or {}
        primary = analysis.get("primary_stage") or {}
        bars = (analysis.get("chanlun") or {}).get("bars") or []
        last_bar = bars[-1] if bars else {}
        price = float(last_bar.get("close") or primary.get("last_close") or 0.0)
        bar_label = str(last_bar.get("label") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))

        action = str(plan.get("action") or "")
        stance = str(resonance.get("stance") or "")
        signal = 0
        if action == "LONG_SETUP" and stance == "BULLISH":
            signal = 1
        elif action in ("AVOID_OR_REDUCE", "SHORT_SETUP") or stance == "BEARISH":
            signal = -1

        sl = plan.get("stop_loss") or (round(price * (1.0 - bot.stop_loss_pct), 4) if price > 0 else None)
        tp = plan.get("target_1") or (round(price * (1.0 + bot.take_profit_pct), 4) if price > 0 else None)
        return {
            "ok": price > 0,
            "signal": signal,
            "bar_label": bar_label,
            "price": price,
            "stop_loss": float(sl) if sl else None,
            "take_profit": float(tp) if tp else None,
            "rationale": plan.get("rationale") or resonance.get("summary") or "缠论三周期共振评估",
            "entry_snapshot": {
                "strategy_id": bot.strategy_id,
                "interval": bot.interval,
                "bar_label": bar_label,
                "reference_price": price,
                "chanlun_stage": primary.get("stage_label"),
                "resonance_verdict": resonance.get("verdict_label"),
                "resonance_confidence": resonance.get("confidence"),
                "plan_action": plan.get("action_label"),
                "trigger_condition": plan.get("trigger_condition"),
            },
        }

    # Standard causal backtest strategy evaluation with persisted parameters
    df = _fetch_closed_bars_df(symbol, bot.interval, bool(bot.closed_bars_only), force_refresh)
    if df.empty or len(df) < 25:
        return {
            "ok": False,
            "error": "可用历史闭合 K 线不足（< 25 根），跳过本轮扫描。",
            "signal": 0,
            "bar_label": None,
            "price": 0.0,
        }

    strat_map = get_available_strategies()
    strat_meta = strat_map[bot.strategy_id]
    strat_cls = strat_meta["class"]
    custom_params = _parse_json(getattr(bot, "strategy_params_json", "{}"), {})
    merged_params = {**(strat_meta.get("default_params") or {}), **(custom_params if isinstance(custom_params, dict) else {})}
    strat = strat_cls(**merged_params)
    sig_series = strat.generate_signals(df)
    last_sig = int(sig_series.iloc[-1]) if len(sig_series) > 0 else 0
    last_row = df.iloc[-1]
    price = float(last_row["close"])
    bar_label = str(last_row["date"])
    sl = round(price * (1.0 - float(bot.stop_loss_pct)), 4)
    tp = round(price * (1.0 + float(bot.take_profit_pct)), 4)

    return {
        "ok": True,
        "signal": last_sig,
        "bar_label": bar_label,
        "price": price,
        "stop_loss": sl,
        "take_profit": tp,
        "rationale": f"{strat_meta['name']} 在闭合 K 线 {bar_label} 输出信号 {last_sig:+d}",
        "entry_snapshot": {
            "strategy_id": bot.strategy_id,
            "strategy_version_id": getattr(bot, "strategy_version_id", None),
            "strategy_params": merged_params,
            "strategy_name": strat_meta["name"],
            "interval": bot.interval,
            "bar_label": bar_label,
            "reference_price": price,
            "signal": last_sig,
            "closed_bars_only": bool(bot.closed_bars_only),
        },
    }


def _compute_order_quantity(
    *,
    market: str,
    current_equity: float,
    entry_price: float,
    stop_loss_price: float,
    risk_per_trade_pct: float,
    max_position_pct: float,
    existing_symbol_value: float,
) -> float:
    """Size position strictly within both per-trade risk budget and max single-symbol exposure."""
    if current_equity <= 0 or entry_price <= 0:
        return 0.0
    risk_budget = current_equity * (risk_per_trade_pct / 100.0)
    risk_per_unit = max(abs(entry_price - stop_loss_price), entry_price * 0.01)
    qty_by_risk = risk_budget / risk_per_unit

    remaining_notional = max(0.0, current_equity * (max_position_pct / 100.0) * 0.95 - existing_symbol_value)
    qty_by_cap = remaining_notional / entry_price
    raw_qty = min(qty_by_risk, qty_by_cap)

    return quantize_order_quantity(raw_qty, market, "BUY")


def _find_position_entry_guards(
    db,
    account_id: int,
    symbol: str,
    default_sl_pct: float,
    default_tp_pct: float,
    avg_cost: float,
) -> tuple[float, float]:
    """Retrieve active stop-loss and take-profit prices from the most recent filled BUY order."""
    last_buy = (
        db.query(ExecutionOrder)
        .filter(
            ExecutionOrder.account_id == account_id,
            ExecutionOrder.symbol == symbol,
            ExecutionOrder.side == "BUY",
            ExecutionOrder.status.in_(["FILLED", "SUBMITTED"]),
        )
        .order_by(ExecutionOrder.id.desc())
        .first()
    )
    sl = float(last_buy.stop_loss_price) if (last_buy and last_buy.stop_loss_price) else avg_cost * (1.0 - default_sl_pct)
    tp = float(last_buy.take_profit_price) if (last_buy and last_buy.take_profit_price) else avg_cost * (1.0 + default_tp_pct)
    return sl, tp


def run_bot_once(
    bot_id: int,
    *,
    dry_run: bool = False,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Execute one scan & trade routing cycle for a TradingBot (supports safe Dry-Run)."""
    ensure_trading_tables()
    ensure_bot_tables()
    db = SessionLocal()
    try:
        _, policy = _ensure_defaults(db)
        bot = db.query(TradingBot).filter_by(id=bot_id).first()
        if bot is None:
            raise LookupError("交易机器人不存在。")
        acct = db.query(BrokerAccount).filter_by(id=bot.account_id).first()
        if acct is None:
            raise LookupError("机器人绑定的交易账户不存在。")

        policy_dict = _serialize_policy(policy)

        if not dry_run and bot.status != "RUNNING":
            raise ValueError(
                f"机器人当前状态为 {bot.status}（非 RUNNING），已拦截直接下单执行；如需测试信号请使用试跑（dry_run=True）。"
            )

        symbols = _parse_json(bot.symbols_json, [])
        if not dry_run and str(getattr(acct, "environment", "") or "").upper() == "LIVE":
            try:
                _verify_live_bot_strategy_admission(
                    db,
                    acct,
                    bot.strategy_id,
                    getattr(bot, "strategy_version_id", None),
                    approval_id=getattr(bot, "approval_id", None),
                    symbols=symbols,
                    risk_per_trade_pct=float(bot.risk_per_trade_pct),
                )
            except ValueError as exc:
                reason = str(exc)
                bot.status = "HALTED_BY_RISK"
                bot.halt_reason = reason[:300]
                bot.last_run_at = _utcnow_naive()
                bot.last_run_summary = reason[:390]
                log = BotRunLog(
                    bot_id=bot.id,
                    dry_run=False,
                    status="HALTED",
                    summary=reason[:390],
                    details_json="[]",
                )
                db.add(log)
                db.commit()
                db.refresh(bot)
                db.refresh(log)
                return {
                    "bot": _serialize_bot(bot, acct),
                    "run_log": _serialize_run_log(log),
                }

        # Hard Kill-Switch check -> immediately halt RUNNING bot execution
        if policy.kill_switch_active and not dry_run:
            reason = f"全局 Kill-Switch 急停锁定中：{policy.kill_switch_reason or '已禁止新开仓'}"
            bot.status = "HALTED_BY_RISK"
            bot.halt_reason = reason[:300]
            bot.last_run_at = _utcnow_naive()
            bot.last_run_summary = reason[:390]
            log = BotRunLog(
                bot_id=bot.id,
                dry_run=False,
                status="HALTED",
                summary=reason[:390],
                details_json="[]",
            )
            db.add(log)
            db.commit()
            db.refresh(bot)
            db.refresh(log)
            return {
                "bot": _serialize_bot(bot, acct),
                "run_log": _serialize_run_log(log),
            }

        details: List[Dict[str, Any]] = []
        signals_detected = 0
        veto_blocked = 0
        orders_submitted = 0
        tripped_kill = False

        # Snapshot existing positions map (for avg_cost lookup on exits)
        latest_snap = (
            db.query(AccountSnapshot)
            .filter_by(account_id=acct.id)
            .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
            .first()
        )
        pos_map: Dict[str, Dict[str, Any]] = {}
        if latest_snap:
            for p in _parse_json(latest_snap.positions_json, []):
                psym = str(p.get("symbol") or "").upper()
                if psym:
                    pos_map[psym] = p

        from models.trading import StrategyPosition
        from trading.execution_service import _estimate_20d_adv

        for sym in symbols:
            ident = resolve_symbol_identity(sym)
            canonical = ident["canonical"]
            market = ident["market"]
            currency = ident["currency"]

            try:
                sig_eval = _evaluate_symbol_signal(canonical, bot, force_refresh=force_refresh)
            except Exception as exc:
                details.append(
                    {
                        "symbol": canonical,
                        "status": "ERROR",
                        "message": f"策略信号计算异常：{type(exc).__name__}",
                    }
                )
                continue

            if not sig_eval.get("ok"):
                details.append(
                    {
                        "symbol": canonical,
                        "status": "SKIPPED",
                        "message": sig_eval.get("error") or "数据不足，跳过",
                    }
                )
                continue

            signal = int(sig_eval["signal"])
            price = float(sig_eval["price"])
            bar_label = str(sig_eval["bar_label"] or "")
            sl_price = sig_eval.get("stop_loss")
            tp_price = sig_eval.get("take_profit")
            ctx = _load_account_risk_context(db, acct, canonical)
            acct_existing_qty = float(ctx["existing_qty"])

            # StrategyPosition attribution: if StrategyPosition ledger has any records on (acct.id, canonical),
            # scope this bot's exit strictly to its own attributed strategy quantity!
            any_strat_rows = (
                db.query(StrategyPosition)
                .filter_by(account_id=acct.id, symbol=canonical)
                .all()
            )
            own_strat_row = next(
                (
                    r
                    for r in any_strat_rows
                    if r.strategy_id == bot.strategy_id
                    and int(r.strategy_version_id or 0) == int(bot.strategy_version_id or 0)
                ),
                None,
            )
            if any_strat_rows:
                existing_qty = min(acct_existing_qty, max(0.0, float(own_strat_row.quantity if own_strat_row else 0.0)))
            else:
                existing_qty = acct_existing_qty

            # 1) Active holding exit management (Stop-Loss / Take-Profit / Signal Exit)
            if existing_qty > 0:
                avg_cost = float(
                    (own_strat_row.avg_entry_price if (own_strat_row and float(own_strat_row.avg_entry_price or 0.0) > 0) else None)
                    or (pos_map.get(canonical) or {}).get("avg_cost")
                    or price
                )
                active_sl, active_tp = _find_position_entry_guards(
                    db, acct.id, canonical, float(bot.stop_loss_pct), float(bot.take_profit_pct), avg_cost
                )
                exit_reason: Optional[str] = None
                if price <= active_sl:
                    exit_reason = "STOP_LOSS"
                elif price >= active_tp:
                    exit_reason = "HIT_T1"
                elif signal == -1:
                    exit_reason = "SIGNAL_EXIT"

                if exit_reason:
                    signals_detected += 1
                    bar_tag = re.sub(r"[^A-Za-z0-9]", "", bar_label)[:14] or "NOW"
                    cid = f"BOT{bot.id}-{canonical}-{bar_tag}-SELL"
                    if dry_run:
                        details.append(
                            {
                                "symbol": canonical,
                                "bar_label": bar_label,
                                "signal": -1,
                                "side": "SELL",
                                "quantity": existing_qty,
                                "price": price,
                                "close_reason": exit_reason,
                                "status": "DRY_RUN_EXIT",
                                "message": f"[试跑] 触发 {exit_reason} 平仓卖出 {existing_qty} {canonical} @ {price:.2f}",
                            }
                        )
                    else:
                        order_res = submit_order_intent(
                            {
                                "account_id": acct.id,
                                "symbol": canonical,
                                "side": "SELL",
                                "order_type": "MARKET",
                                "quantity": existing_qty,
                                "reference_price": price,
                                "currency": currency,
                                "client_order_id": cid,
                                "source": "BOT",
                                "strategy_id": bot.strategy_id,
                                "strategy_version_id": getattr(bot, "strategy_version_id", None),
                                "approval_id": getattr(bot, "approval_id", None),
                                "bot_id": bot.id,
                                "close_reason": exit_reason,
                                "entry_snapshot": sig_eval.get("entry_snapshot"),
                                "note": f"Bot #{bot.id} 自动平仓 ({exit_reason})",
                            }
                        )
                        ord_data = order_res["order"]
                        if ord_data["status"] in ("FILLED", "PARTIALLY_FILLED", "SUBMITTED", "PENDING_CONFIRM"):
                            orders_submitted += 1
                        details.append(
                            {
                                "symbol": canonical,
                                "bar_label": bar_label,
                                "signal": -1,
                                "side": "SELL",
                                "quantity": existing_qty,
                                "price": price,
                                "close_reason": exit_reason,
                                "order_id": ord_data["id"],
                                "order_status": ord_data["status"],
                                "status": ord_data["status"],
                                "message": f"平仓委托 {ord_data['status']}（{exit_reason}）",
                            }
                        )
                    continue

                details.append(
                    {
                        "symbol": canonical,
                        "bar_label": bar_label,
                        "signal": signal,
                        "price": price,
                        "status": "HOLDING",
                        "message": f"持仓观察中（本策略持仓 {existing_qty}，保护止损 {active_sl:.2f} / 止盈 {active_tp:.2f}）",
                    }
                )
                continue

            # 2) Flat position -> check BUY entry signal
            if signal != 1:
                details.append(
                    {
                        "symbol": canonical,
                        "bar_label": bar_label,
                        "signal": signal,
                        "price": price,
                        "status": "NO_SIGNAL",
                        "message": sig_eval.get("rationale") or "无开仓信号",
                    }
                )
                continue

            # 2b) Anti-revenge-trading cooldown guard after a STOP_LOSS exit on this symbol
            if int(bot.cooldown_bars or 0) > 0:
                last_sl = (
                    db.query(ExecutionOrder)
                    .filter(
                        ExecutionOrder.bot_id == bot.id,
                        ExecutionOrder.symbol == canonical,
                        ExecutionOrder.side == "SELL",
                        ExecutionOrder.close_reason == "STOP_LOSS",
                        ExecutionOrder.status == "FILLED",
                    )
                    .order_by(ExecutionOrder.id.desc())
                    .first()
                )
                if last_sl is not None:
                    snap_sl = _parse_json(last_sl.entry_snapshot_json, {}) or {}
                    sl_bar = str(snap_sl.get("bar_label") or "")
                    in_cooldown = False
                    bar_unit_secs = 3600.0 if bot.interval == "60m" else 86400.0
                    try:
                        if sl_bar and bar_label and len(sl_bar) >= 10 and len(bar_label) >= 10:
                            fmt = "%Y-%m-%d %H:%M" if (" " in sl_bar and " " in bar_label) else "%Y-%m-%d"
                            dt_sl = datetime.strptime(sl_bar[: 16 if fmt.endswith("%M") else 10], fmt)
                            dt_cur = datetime.strptime(bar_label[: 16 if fmt.endswith("%M") else 10], fmt)
                            elapsed_bars = (dt_cur - dt_sl).total_seconds() / bar_unit_secs
                            in_cooldown = elapsed_bars < int(bot.cooldown_bars)
                        elif last_sl.created_at is not None:
                            elapsed_bars = (_utcnow_naive() - last_sl.created_at).total_seconds() / bar_unit_secs
                            in_cooldown = elapsed_bars < int(bot.cooldown_bars)
                    except Exception:
                        in_cooldown = False

                    if in_cooldown:
                        details.append(
                            {
                                "symbol": canonical,
                                "bar_label": bar_label,
                                "signal": 1,
                                "price": price,
                                "status": "COOLDOWN_ACTIVE",
                                "message": f"该标的于 {sl_bar or '近期'} 刚触发止损，尚在 {bot.cooldown_bars} 根 {bot.interval} K 线冷静期内（防连亏报复性开仓）。",
                            }
                        )
                        continue

            # 2c) Composable Protections Guard (Freqtrade-inspired StoplossGuard & LowProfitSymbolGuard)
            prot = evaluate_protections(acct.id, canonical)
            if prot["locked"]:
                details.append(
                    {
                        "symbol": canonical,
                        "bar_label": bar_label,
                        "signal": 1,
                        "price": price,
                        "status": "PROTECTION_LOCKED",
                        "protections": prot["active_locks"],
                        "message": prot["reason"] or "触发高频止损或连亏标的保护锁，暂停开仓。",
                    }
                )
                continue

            signals_detected += 1
            raw_sl = float(sl_price) if sl_price and float(sl_price) < price else price * (1.0 - float(bot.stop_loss_pct))
            raw_tp = float(tp_price) if tp_price and float(tp_price) > price else price * (1.0 + float(bot.take_profit_pct))
            eff_sl = quantize_order_price(raw_sl, market)
            eff_tp = quantize_order_price(raw_tp, market)

            qty = _compute_order_quantity(
                market=market,
                current_equity=ctx["current_equity"],
                entry_price=price,
                stop_loss_price=eff_sl,
                risk_per_trade_pct=float(bot.risk_per_trade_pct),
                max_position_pct=float(policy_dict["max_position_pct"]),
                existing_symbol_value=float(ctx["existing_val"]),
            )
            if qty <= 0:
                details.append(
                    {
                        "symbol": canonical,
                        "bar_label": bar_label,
                        "signal": 1,
                        "side": "BUY",
                        "price": price,
                        "status": "SIZING_TOO_SMALL",
                        "message": "按账户净值与止损距离折算后不足最小可交易数量，跳过开仓。",
                    }
                )
                continue

            # 3) AI Black-Swan & Devil's Advocate Veto Filter
            veto_res: Optional[Dict[str, Any]] = None
            if bot.enable_ai_veto:
                veto_res = evaluate_trade_veto(
                    symbol=canonical,
                    side="BUY",
                    strategy_id=bot.strategy_id,
                    entry_price=price,
                    stop_loss_price=eff_sl,
                    take_profit_price=eff_tp,
                    fail_safe_mode=bot.veto_fail_safe_mode,
                    enable_llm=True,
                )
                if veto_res["decision"] == "VETO_BLOCK":
                    veto_blocked += 1

            adv_20d = _estimate_20d_adv(canonical)
            use_laws = bool(getattr(bot, "enforce_trade_laws", False))
            bar_tag = re.sub(r"[^A-Za-z0-9]", "", bar_label)[:14] or "NOW"
            cid = f"BOT{bot.id}-{canonical}-{bar_tag}-BUY"
            snapshot = dict(sig_eval.get("entry_snapshot") or {})
            snapshot["stop_loss_price"] = eff_sl
            snapshot["take_profit_price"] = eff_tp
            snapshot["risk_per_trade_pct"] = float(bot.risk_per_trade_pct)
            if veto_res:
                snapshot["veto_decision"] = veto_res["decision"]
                snapshot["veto_risk_score"] = veto_res["risk_score"]

            if dry_run:
                sim_qty = qty
                if veto_res and veto_res["decision"] == "REDUCE_HALF":
                    sim_qty = max(0.0001, round(qty * 0.5, 6)) if market == "crypto" else max(1.0, float(int(qty // 2)))
                if veto_res and veto_res["decision"] == "VETO_BLOCK":
                    details.append(
                        {
                            "symbol": canonical,
                            "bar_label": bar_label,
                            "signal": 1,
                            "side": "BUY",
                            "quantity": qty,
                            "price": price,
                            "stop_loss_price": eff_sl,
                            "take_profit_price": eff_tp,
                            "veto": veto_res,
                            "status": "DRY_RUN_VETO_BLOCKED",
                            "message": f"[试跑] AI 黑天鹅拦截：{veto_res['reason']}",
                        }
                    )
                else:
                    req = OrderRequest(
                        client_order_id=cid,
                        symbol=canonical,
                        market=market,
                        side="BUY",
                        order_type="MARKET",
                        quantity=sim_qty,
                        reference_price=price,
                        stop_loss_price=eff_sl,
                        take_profit_price=eff_tp,
                        currency=currency,
                    )
                    rg = RiskGuard.evaluate(
                        order_req=req,
                        account_broker=acct.broker,
                        account_environment=acct.environment,
                        account_access_mode=acct.access_mode,
                        policy=policy_dict,
                        current_equity=ctx["current_equity"],
                        existing_symbol_qty=ctx["existing_qty"],
                        existing_symbol_value=ctx["existing_val"],
                        total_holdings_value=ctx["total_holdings_value"],
                        avg_daily_volume=adv_20d,
                        require_liquidity_data=True,
                        same_day_bought_qty=ctx["same_day_bought_qty"],
                        day_start_equity=ctx["day_start_equity"],
                        peak_equity=ctx["peak_equity"],
                        today_order_count=ctx["today_order_count"],
                        held_symbols=ctx["held_symbols"],
                    )
                    appr_ok = True
                    appr_err = None
                    if str(getattr(acct, "environment", "") or "").upper() == "LIVE":
                        try:
                            from strategy_lab.registry import verify_strategy_live_approval

                            verify_strategy_live_approval(
                                db,
                                account_id=int(acct.id),
                                account_environment=acct.environment,
                                strategy_id=bot.strategy_id,
                                strategy_version_id=getattr(bot, "strategy_version_id", None),
                                approval_id=getattr(bot, "approval_id", None),
                                symbol=canonical,
                                order_notional=sim_qty * price,
                                risk_per_trade_pct=float(bot.risk_per_trade_pct),
                            )
                        except ValueError as exc:
                            appr_ok = False
                            appr_err = str(exc)
                    eff_allowed = rg.allowed and appr_ok
                    details.append(
                        {
                            "symbol": canonical,
                            "bar_label": bar_label,
                            "signal": 1,
                            "side": "BUY",
                            "quantity": sim_qty,
                            "price": price,
                            "stop_loss_price": eff_sl,
                            "take_profit_price": eff_tp,
                            "veto": veto_res,
                            "risk_allowed": eff_allowed,
                            "requires_human_confirm": rg.requires_human_confirmation or bool(veto_res and veto_res.get("force_human_confirm")),
                            "status": "DRY_RUN_READY" if eff_allowed else "DRY_RUN_RISK_REJECTED",
                            "message": (
                                f"[试跑] 通过 Veto({veto_res['decision'] if veto_res else 'OFF'}) & RiskGuard，"
                                f"拟买入 {sim_qty} {canonical} @ {price:.2f}（SL {eff_sl:.2f} / TP {eff_tp:.2f}）"
                                if eff_allowed
                                else f"[试跑] 被风控/实盘授权拦截：{appr_err or rg.summary}"
                            ),
                        }
                    )
                continue

            # Live / Paper / Semi-Auto execution through unified submit_order_intent
            strat_spec = get_available_strategies().get(bot.strategy_id) or {}
            bot_thesis = str(sig_eval.get("rationale") or strat_spec.get("description") or f"{bot.strategy_id} 量化开仓信号")[:240]
            bot_invalidation = str(
                strat_spec.get("invalidation_conditions") or f"跌破保护止损价 {eff_sl:.2f} 或趋势结构破坏"
            )[:240]
            order_res = submit_order_intent(
                {
                    "account_id": acct.id,
                    "symbol": canonical,
                    "side": "BUY",
                    "order_type": "MARKET",
                    "quantity": qty,
                    "reference_price": price,
                    "stop_loss_price": eff_sl,
                    "take_profit_price": eff_tp,
                    "avg_daily_volume": adv_20d,
                    "account_equity": ctx["current_equity"],
                    "thesis": bot_thesis,
                    "invalidation": bot_invalidation,
                    "currency": currency,
                    "client_order_id": cid,
                    "source": "BOT",
                    "strategy_id": bot.strategy_id,
                    "strategy_version_id": getattr(bot, "strategy_version_id", None),
                    "approval_id": getattr(bot, "approval_id", None),
                    "bot_id": bot.id,
                    "enforce_trade_laws": use_laws,
                    "veto_result": veto_res,
                    "entry_snapshot": snapshot,
                    "note": f"Bot #{bot.id} ({bot.strategy_id}) 信号触发",
                }
            )
            ord_data = order_res["order"]
            rg_eval = order_res.get("risk_evaluation") or {}
            if rg_eval.get("auto_trigger_kill_switch"):
                tripped_kill = True
            if ord_data["status"] in ("FILLED", "SUBMITTED", "PENDING_CONFIRM"):
                orders_submitted += 1
            details.append(
                {
                    "symbol": canonical,
                    "bar_label": bar_label,
                    "signal": 1,
                    "side": "BUY",
                    "quantity": ord_data["quantity"],
                    "price": price,
                    "stop_loss_price": eff_sl,
                    "take_profit_price": eff_tp,
                    "veto": veto_res,
                    "order_id": ord_data["id"],
                    "order_status": ord_data["status"],
                    "duplicate": bool(order_res.get("duplicate")),
                    "status": ord_data["status"],
                    "message": ord_data.get("reject_reason") or f"委托状态：{ord_data['status']}",
                }
            )

        # Update bot counters & write BotRunLog
        now = _utcnow_naive()
        summary = (
            f"{'[试跑 Dry-Run] ' if dry_run else ''}扫描 {len(symbols)} 个标的："
            f"信号 {signals_detected} · Veto拦截 {veto_blocked} · 落单/待审 {orders_submitted}"
        )
        bot.total_runs = int(bot.total_runs or 0) + 1
        if not dry_run:
            bot.total_signals = int(bot.total_signals or 0) + signals_detected
            bot.total_orders = int(bot.total_orders or 0) + orders_submitted
            bot.total_veto_blocks = int(bot.total_veto_blocks or 0) + veto_blocked
            if tripped_kill:
                bot.status = "HALTED_BY_RISK"
                bot.halt_reason = "账户总回撤触发自动熔断，机器人已安全暂停"
        bot.last_run_at = now
        bot.last_run_summary = summary[:390]

        log = BotRunLog(
            bot_id=bot.id,
            dry_run=dry_run,
            status="HALTED" if tripped_kill else "COMPLETED",
            symbols_scanned=len(symbols),
            signals_detected=signals_detected,
            veto_blocked=veto_blocked,
            orders_submitted=orders_submitted,
            summary=summary[:390],
            details_json=json.dumps(details, ensure_ascii=False),
        )
        db.add(log)
        db.commit()
        db.refresh(bot)
        db.refresh(log)

        return {
            "bot": _serialize_bot(bot, acct),
            "run_log": _serialize_run_log(log),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def run_all_active_bots(force_refresh: bool = False) -> Dict[str, Any]:
    """Advance all RUNNING autonomous bots (called by APScheduler or manual trigger)."""
    ensure_trading_tables()
    ensure_bot_tables()
    db = SessionLocal()
    try:
        bot_ids = [r[0] for r in db.query(TradingBot.id).filter_by(status="RUNNING").all()]
    finally:
        db.close()

    results = []
    for bid in bot_ids:
        try:
            res = run_bot_once(bid, dry_run=False, force_refresh=force_refresh)
            results.append(
                {
                    "bot_id": bid,
                    "ok": True,
                    "status": res["bot"]["status"],
                    "orders_submitted": res["run_log"]["orders_submitted"],
                    "veto_blocked": res["run_log"]["veto_blocked"],
                }
            )
        except Exception as exc:
            logger.warning("Autonomous bot #%s failed during cycle: %s", bid, exc)
            results.append({"bot_id": bid, "ok": False, "error": str(exc)})
    return {"processed": len(results), "results": results}
