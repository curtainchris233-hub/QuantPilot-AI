"""Zero-Capital Shadow Trading Engine with Non-Negotiable Mortality Engineering & Obituaries.

Allows strategies validated via Walk-Forward OOS to run forward on live market data with zero capital
at risk, tracking real forward win rate, profit factor, max drawdown, and automatically killing
underperforming sessions into structured post-mortem obituaries when they breach `max_allowed_dd_pct`.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd

from backtest.execution_model import (
    compute_leg_execution,
    is_limit_locked,
    next_open_entry,
    resolve_market_execution_spec,
    round_sell_quantity,
)
from backtest.strategies import get_available_strategies
from data_gateway.gateway import gateway
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_shadow_tables
from models.shadow import ShadowSession, ShadowTrade
from services.sample_policy import (
    MIN_WIN_RATE_SAMPLES,
    rate_pct_if_sufficient,
    sample_is_sufficient,
)

logger = logging.getLogger(__name__)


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


def _compute_session_stats(session: ShadowSession, trades: List[ShadowTrade]) -> Dict[str, Any]:
    closed = [t for t in trades if t.pnl is not None]
    trade_count = len(closed)
    wins = [t for t in closed if (t.pnl or 0.0) > 0]
    losses = [t for t in closed if (t.pnl or 0.0) < 0]
    raw_win_rate = round((len(wins) / trade_count) * 100.0, 2) if trade_count > 0 else None
    published_win_rate = rate_pct_if_sufficient(
        len(wins),
        trade_count,
        minimum=MIN_WIN_RATE_SAMPLES,
        digits=2,
    )
    gross_profit = sum(float(t.pnl or 0.0) for t in wins)
    gross_loss = abs(sum(float(t.pnl or 0.0) for t in losses))
    profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 1e-9 else None
    total_ret_pct = round(
        ((float(session.current_equity) - float(session.initial_capital)) / max(float(session.initial_capital), 1e-9))
        * 100.0,
        2,
    )
    elapsed_days = (
        round(max(0.0, (_utcnow_naive() - session.created_at).total_seconds() / 86400.0), 1)
        if session.created_at
        else 0.0
    )
    exp_ret = getattr(session, "expected_return_pct", None)
    return_drift_pct = round(total_ret_pct - float(exp_ret), 2) if exp_ret is not None else None

    min_req_trades = max(MIN_WIN_RATE_SAMPLES, int(session.min_graduation_trades or MIN_WIN_RATE_SAMPLES))
    pf_ok = (profit_factor is not None and profit_factor >= 1.25) or (gross_loss <= 1e-9 and trade_count >= min_req_trades)
    graduation_ready = bool(
        session.status == "RUNNING"
        and trade_count >= min_req_trades
        and (raw_win_rate or 0.0) >= 45.0
        and pf_ok
        and total_ret_pct > 0
        and float(session.max_drawdown_pct) < float(session.max_allowed_dd_pct) * 0.7
    )
    return {
        "trade_count": trade_count,
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": published_win_rate,
        "win_rate_sample_sufficient": sample_is_sufficient(
            trade_count,
            minimum=MIN_WIN_RATE_SAMPLES,
        ),
        "min_win_rate_samples": MIN_WIN_RATE_SAMPLES,
        "effective_min_graduation_trades": min_req_trades,
        "profit_factor": profit_factor,
        "total_return_pct": total_ret_pct,
        "elapsed_days": elapsed_days,
        "return_drift_pct": return_drift_pct,
        "graduation_ready": graduation_ready,
    }


def _serialize_trade(t: ShadowTrade) -> Dict[str, Any]:
    return {
        "id": t.id,
        "session_id": t.session_id,
        "symbol": t.symbol,
        "action": t.action,
        "bar_label": t.bar_label,
        "price": round(float(t.price), 4),
        "quantity": round(float(t.quantity), 6),
        "fee": round(float(t.fee), 4),
        "notional": round(float(t.notional), 2),
        "pnl": round(float(t.pnl), 2) if t.pnl is not None else None,
        "pnl_pct": round(float(t.pnl_pct), 2) if t.pnl_pct is not None else None,
        "equity_after": round(float(t.equity_after), 2),
        "reason": t.reason,
        "created_at": _iso_utc(t.created_at),
    }


def _serialize_session(session: ShadowSession, trades: List[ShadowTrade], include_trades: bool = False) -> Dict[str, Any]:
    stats = _compute_session_stats(session, trades)
    ver_id = getattr(session, "strategy_version_id", None)
    track = "SANDBOX_EXPLORATORY"
    ver_state = "RESEARCH"
    if ver_id:
        try:
            from database import ensure_strategy_tables
            from models.strategy_registry import StrategyVersion
            from strategy_lab.registry import is_forward_session, serialize_strategy_version

            ensure_strategy_tables()
            db_v = SessionLocal()
            try:
                v_row = db_v.query(StrategyVersion).filter_by(id=int(ver_id)).first()
                if v_row is not None:
                    ver_state = serialize_strategy_version(v_row)["lifecycle_state"]
                    if is_forward_session(v_row, session):
                        track = "FORMAL_VALIDATION"
            finally:
                db_v.close()
        except Exception:
            pass
    out = {
        "id": session.id,
        "name": session.name,
        "symbol": session.symbol,
        "market": session.market,
        "currency": session.currency,
        "strategy_id": session.strategy_id,
        "strategy_version_id": ver_id,
        "strategy_lifecycle_state": ver_state,
        "track": track,
        "track_label_zh": "正式前向验证轨（已过10阶）" if track == "FORMAL_VALIDATION" else "探索沙盒观察轨（未计入实盘晋级）",
        "strategy_params": _parse_json(session.strategy_params_json, {}),
        "interval": session.interval,
        "initial_capital": round(float(session.initial_capital), 2),
        "cash": round(float(session.cash), 2),
        "position_qty": round(float(session.position_qty), 6),
        "avg_entry_price": round(float(session.avg_entry_price), 4),
        "stop_loss_pct": float(session.stop_loss_pct),
        "take_profit_pct": float(session.take_profit_pct),
        "trailing_stop_pct": float(session.trailing_stop_pct) if session.trailing_stop_pct is not None else None,
        "partial_tp_pct": float(session.partial_tp_pct) if session.partial_tp_pct is not None else None,
        "cooldown_bars": int(session.cooldown_bars),
        "cooldown_remaining": int(session.cooldown_remaining),
        "closed_bars_only": bool(session.closed_bars_only),
        "peak_equity": round(float(session.peak_equity), 2),
        "current_equity": round(float(session.current_equity), 2),
        "max_drawdown_pct": round(float(session.max_drawdown_pct), 2),
        "max_allowed_dd_pct": round(float(session.max_allowed_dd_pct), 2),
        "min_graduation_trades": max(
            MIN_WIN_RATE_SAMPLES,
            int(session.min_graduation_trades or MIN_WIN_RATE_SAMPLES),
        ),
        "expected_return_pct": getattr(session, "expected_return_pct", None),
        "expected_sharpe": getattr(session, "expected_sharpe", None),
        "expected_win_rate_pct": getattr(session, "expected_win_rate_pct", None),
        "is_archived": bool(getattr(session, "is_archived", False)),
        "archived_at": _iso_utc(getattr(session, "archived_at", None)),
        "status": session.status,
        "obituary": _parse_json(session.obituary_json, None),
        "last_bar_label": session.last_bar_label,
        "last_signal": int(session.last_signal or 0),
        "last_note": session.last_note,
        "last_checked_at": _iso_utc(session.last_checked_at),
        "created_at": _iso_utc(session.created_at),
        "updated_at": _iso_utc(session.updated_at),
        "stats": stats,
    }
    if include_trades:
        out["trades"] = [_serialize_trade(t) for t in trades]
    return out


def _normalized_shadow_params(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Return the exact deterministic fields that define a reusable paper session."""
    params = payload.get("strategy_params") or {}
    if not isinstance(params, dict):
        params = {}
    trailing_raw = payload.get("trailing_stop_pct")
    partial_raw = payload.get("partial_tp_pct")
    return {
        "strategy_id": str(payload.get("strategy_id") or "chanlun_structure").strip(),
        "interval": str(payload.get("interval") or "1d").strip().lower(),
        "initial_capital": float(payload.get("initial_capital") or 100000.0),
        "max_allowed_dd_pct": float(payload.get("max_allowed_dd_pct") or 12.0),
        "stop_loss_pct": float(payload.get("stop_loss_pct") if payload.get("stop_loss_pct") is not None else 0.06),
        "take_profit_pct": float(
            payload.get("take_profit_pct") if payload.get("take_profit_pct") is not None else 0.15
        ),
        "trailing_stop_pct": float(trailing_raw) if trailing_raw not in (None, "") else None,
        "partial_tp_pct": float(partial_raw) if partial_raw not in (None, "") else None,
        "cooldown_bars": max(
            0,
            min(
                int(payload.get("cooldown_bars") if payload.get("cooldown_bars") is not None else 3),
                30,
            ),
        ),
        "closed_bars_only": bool(payload.get("closed_bars_only", True)),
        "min_graduation_trades": max(
            MIN_WIN_RATE_SAMPLES,
            min(
                int(payload.get("min_graduation_trades") or MIN_WIN_RATE_SAMPLES),
                50,
            ),
        ),
        "strategy_params_key": json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
    }


def find_reusable_shadow_session(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return the active session for an identical paper configuration, if one exists.

    This closes the common double-submit / repeat-click path before it creates another
    independent forward ledger. Paused sessions are reused too, so the user resumes the
    existing evidence trail instead of silently starting a competing one.
    """
    if payload.get("reuse_existing") is False:
        return None
    ensure_shadow_tables()
    raw_sym = str(payload.get("symbol") or "").strip().upper()
    if not raw_sym:
        raise ValueError("请指定影子盘标的（symbol）。")
    canonical = resolve_symbol_identity(raw_sym)["canonical"]
    expected = _normalized_shadow_params(payload)
    strategy_id = expected["strategy_id"]
    if strategy_id not in get_available_strategies():
        raise ValueError(f"不支持的策略 ID：{strategy_id}")
    if expected["interval"] not in ("1d", "60m"):
        raise ValueError("影子盘周期仅支持 1d 或 60m。")
    if expected["initial_capital"] < 100.0:
        raise ValueError("影子盘虚拟初始资金需不小于 100。")
    if not (2.0 <= expected["max_allowed_dd_pct"] <= 40.0):
        raise ValueError("策略淘汰最大回撤线（max_allowed_dd_pct）须在 2% ~ 40% 之间。")

    db = SessionLocal()
    try:
        candidates = (
            db.query(ShadowSession)
            .filter(
                ShadowSession.symbol == canonical,
                ShadowSession.strategy_id == strategy_id,
                ShadowSession.interval == expected["interval"],
                ShadowSession.status.in_(("RUNNING", "PAUSED")),
            )
            .order_by(ShadowSession.created_at.desc(), ShadowSession.id.desc())
            .all()
        )
        for session in candidates:
            if bool(getattr(session, "is_archived", False)):
                continue
            params = _parse_json(session.strategy_params_json, {})
            if json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(",", ":")) != expected["strategy_params_key"]:
                continue
            numeric_pairs = (
                ("initial_capital", session.initial_capital),
                ("max_allowed_dd_pct", session.max_allowed_dd_pct),
                ("stop_loss_pct", session.stop_loss_pct),
                ("take_profit_pct", session.take_profit_pct),
                ("trailing_stop_pct", session.trailing_stop_pct),
                ("partial_tp_pct", session.partial_tp_pct),
            )
            if any(
                (expected[name] is None) != (actual is None)
                or (
                    expected[name] is not None
                    and abs(float(expected[name]) - float(actual)) > 1e-9
                )
                for name, actual in numeric_pairs
            ):
                continue
            if int(session.cooldown_bars) != expected["cooldown_bars"]:
                continue
            if bool(session.closed_bars_only) != expected["closed_bars_only"]:
                continue
            if int(session.min_graduation_trades) != expected["min_graduation_trades"]:
                continue
            requested_version = payload.get("strategy_version_id")
            if requested_version not in (None, "") and int(session.strategy_version_id or 0) != int(requested_version):
                continue
            trades = (
                db.query(ShadowTrade)
                .filter_by(session_id=session.id)
                .order_by(ShadowTrade.id.asc())
                .all()
            )
            return _serialize_session(session, trades, include_trades=True)
    finally:
        db.close()
    return None


def create_shadow_session(payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_shadow_tables()
    raw_sym = str(payload.get("symbol") or "").strip().upper()
    if not raw_sym:
        raise ValueError("请指定影子盘标的（symbol）。")
    ident = resolve_symbol_identity(raw_sym)
    canonical = ident["canonical"]

    strategy_id = str(payload.get("strategy_id") or "chanlun_structure").strip()
    available = get_available_strategies()
    if strategy_id not in available:
        raise ValueError(f"不支持的策略 ID：{strategy_id}")

    interval = str(payload.get("interval") or "1d").strip().lower()
    if interval not in ("1d", "60m"):
        raise ValueError("影子盘周期仅支持 1d 或 60m。")

    initial_capital = float(payload.get("initial_capital") or 100000.0)
    if initial_capital < 100.0:
        raise ValueError("影子盘虚拟初始资金需不小于 100。")

    max_allowed_dd_pct = float(payload.get("max_allowed_dd_pct") or 12.0)
    if not (2.0 <= max_allowed_dd_pct <= 40.0):
        raise ValueError("策略淘汰最大回撤线（max_allowed_dd_pct）须在 2% ~ 40% 之间。")

    stop_loss_pct = float(payload.get("stop_loss_pct") if payload.get("stop_loss_pct") is not None else 0.06)
    take_profit_pct = float(payload.get("take_profit_pct") if payload.get("take_profit_pct") is not None else 0.15)
    trailing_raw = payload.get("trailing_stop_pct")
    trailing_stop_pct = float(trailing_raw) if trailing_raw not in (None, "") else None
    partial_raw = payload.get("partial_tp_pct")
    partial_tp_pct = float(partial_raw) if partial_raw not in (None, "") else None
    cooldown_bars = max(0, min(int(payload.get("cooldown_bars") if payload.get("cooldown_bars") is not None else 3), 30))
    closed_bars_only = bool(payload.get("closed_bars_only", True))
    min_grad = max(
        MIN_WIN_RATE_SAMPLES,
        min(
            int(payload.get("min_graduation_trades") or MIN_WIN_RATE_SAMPLES),
            50,
        ),
    )
    params = payload.get("strategy_params") or {}
    if not isinstance(params, dict):
        params = {}

    ver_id = payload.get("strategy_version_id")
    if ver_id in (None, ""):
        try:
            from strategy_lab.registry import get_or_create_strategy_version

            ver = get_or_create_strategy_version(strategy_id, params=params, timeframe=interval, target_symbol=canonical)
            ver_id = ver["id"]
        except Exception:
            ver_id = None
    else:
        ver_id = int(ver_id)

    name = str(payload.get("name") or "").strip()
    if not name:
        name = f"{canonical} · {available[strategy_id]['name'].split('(')[0].strip()} ({interval})"

    db = SessionLocal()
    try:
        sess = ShadowSession(
            name=name[:120],
            symbol=canonical,
            market=ident["market"],
            currency=ident["currency"],
            strategy_id=strategy_id,
            strategy_version_id=ver_id,
            strategy_params_json=json.dumps(params, ensure_ascii=False),
            interval=interval,
            initial_capital=initial_capital,
            cash=initial_capital,
            peak_equity=initial_capital,
            current_equity=initial_capital,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            trailing_stop_pct=trailing_stop_pct,
            partial_tp_pct=partial_tp_pct,
            cooldown_bars=cooldown_bars,
            closed_bars_only=closed_bars_only,
            max_allowed_dd_pct=max_allowed_dd_pct,
            min_graduation_trades=min_grad,
            expected_return_pct=float(payload["expected_return_pct"]) if payload.get("expected_return_pct") is not None else None,
            expected_sharpe=float(payload["expected_sharpe"]) if payload.get("expected_sharpe") is not None else None,
            expected_win_rate_pct=float(payload["expected_win_rate_pct"]) if payload.get("expected_win_rate_pct") is not None else None,
            status="RUNNING",
        )
        db.add(sess)
        db.commit()
        db.refresh(sess)
        return _serialize_session(sess, [], include_trades=True)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _write_mortality_obituary(session: ShadowSession, trades: List[ShadowTrade], cause: str) -> Dict[str, Any]:
    stats = _compute_session_stats(session, trades)
    closed = [t for t in trades if t.pnl is not None]
    worst_trade = min(closed, key=lambda t: float(t.pnl or 0.0)) if closed else None
    lessons: List[str] = []
    if (
        stats["trade_count"] >= MIN_WIN_RATE_SAMPLES
        and stats["win_rate_pct"] is not None
        and stats["win_rate_pct"] < 40.0
    ):
        lessons.append("前向胜率偏低，建议拉长高周期过滤或加严入场共振条件。")
    if float(session.max_drawdown_pct) >= float(session.max_allowed_dd_pct):
        lessons.append("触发不可协商回撤淘汰线，表明该策略在当前市场状态存在明显失效，禁止带伤晋级实盘。")
    if not lessons:
        lessons.append("实盘前影子验证未能守住风控边界，已自动归档供下一轮策略参数迭代参考。")

    obituary = {
        "died_at": datetime.now(timezone.utc).isoformat(),
        "cause_of_death": cause,
        "symbol": session.symbol,
        "strategy_id": session.strategy_id,
        "interval": session.interval,
        "initial_capital": round(float(session.initial_capital), 2),
        "final_equity": round(float(session.current_equity), 2),
        "total_return_pct": stats["total_return_pct"],
        "max_drawdown_pct": round(float(session.max_drawdown_pct), 2),
        "mortality_limit_pct": round(float(session.max_allowed_dd_pct), 2),
        "trade_count": stats["trade_count"],
        "win_rate_pct": stats["win_rate_pct"],
        "profit_factor": stats["profit_factor"],
        "worst_trade": _serialize_trade(worst_trade) if worst_trade else None,
        "lessons": lessons,
    }
    session.obituary_json = json.dumps(obituary, ensure_ascii=False)
    return obituary


def step_shadow_session(
    session_id: int,
    *,
    bars_override: Optional[List[Dict[str, Any]]] = None,
    force_refresh: bool = False,
    closed_bars_now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Evaluate the latest closed bar for a running ShadowSession, execute virtual fills, and check mortality."""
    ensure_shadow_tables()
    db = SessionLocal()
    try:
        sess = db.query(ShadowSession).filter_by(id=session_id).first()
        if sess is None:
            raise LookupError("影子盘会话不存在。")

        trades = (
            db.query(ShadowTrade)
            .filter_by(session_id=sess.id)
            .order_by(ShadowTrade.id.asc())
            .all()
        )
        if sess.status != "RUNNING":
            return {
                "stepped": False,
                "reason": f"当前会话状态为 {sess.status}（非 RUNNING），跳过推演。",
                "session": _serialize_session(sess, trades, include_trades=True),
            }

        if bars_override is not None:
            raw_bars = list(bars_override)
        else:
            period = "3mo" if sess.interval == "60m" else "1y"
            raw_bars, _ = gateway.get_trend_bars(
                sess.symbol,
                interval=sess.interval,
                period=period,
                force_refresh=force_refresh,
            )

        if not raw_bars or len(raw_bars) < 35:
            sess.last_checked_at = _utcnow_naive()
            sess.last_note = "行情 K 线样本不足（< 35 根），本轮跳过。"
            db.commit()
            return {
                "stepped": False,
                "reason": sess.last_note,
                "session": _serialize_session(sess, trades, include_trades=True),
            }

        # Exclude unclosed bars through the single contract (`backtest.closed_bars`);
        # NEXT_OPEN semantics below are unchanged.
        if sess.closed_bars_only and raw_bars:
            from backtest.closed_bars import select_closed_bars

            eval_bars = select_closed_bars(
                raw_bars, symbol=sess.symbol, interval=sess.interval, now_utc=closed_bars_now_utc
            )
        else:
            eval_bars = raw_bars
        # ------------------------------------------------------------------
        # NEXT_OPEN 契约（与 backtest.execution_model 一致）：
        # 信号由「最后一根已闭合决策 bar」的收盘产生，成交只能发生在「下一根执行 bar
        # 的开盘价」，绝不允许用产生信号的那根 bar 自己的收盘价成交。
        # ------------------------------------------------------------------
        exec_bar = eval_bars[-1]
        decision_bars = eval_bars[:-1]
        if len(decision_bars) < 2:
            sess.last_checked_at = _utcnow_naive()
            sess.last_note = "可用决策 K 线不足 2 根，本轮跳过（NEXT_OPEN 需要至少一根前序 bar）。"
            db.commit()
            return {
                "stepped": False,
                "reason": sess.last_note,
                "session": _serialize_session(sess, trades, include_trades=True),
            }

        exec_label = str(exec_bar.get("label") or exec_bar.get("date") or "")
        decision_bar = decision_bars[-1]
        decision_label = str(decision_bar.get("label") or decision_bar.get("date") or "")
        exec_open_p = float(exec_bar["open"])
        exec_close_p = float(exec_bar["close"])
        sig_close_p = float(decision_bar["close"])
        sig_high_p = float(decision_bar["high"])
        # Trades are stamped with the bar they actually filled on (the execution bar).
        bar_label = exec_label
        if sess.strategy_version_id:
            from models.strategy_registry import StrategyVersion
            from strategy_lab.registry import forward_fill_time

            version = db.get(StrategyVersion, sess.strategy_version_id)
            if version is not None and version.linked_shadow_session_id == sess.id:
                fill_time = forward_fill_time(sess, bar_label)
                if fill_time is None or not sess.created_at <= fill_time <= _utcnow_naive():
                    return {"stepped": False, "reason": "等待会话创建后的有效行情。",
                            "session": _serialize_session(sess, trades, include_trades=True)}
        # Valuation marks to the latest closed bar close (known at end of that bar).
        close_p = exec_close_p

        # Normalize DataFrame for strategy (preserve full timestamp label for 60m!)
        from strategy_lab.indicators import normalize_market_code, periods_per_year_for

        mkt_code = normalize_market_code(sess.symbol, sess.market)
        df = pd.DataFrame(
            [
                {
                    "date": str(b.get("label") or b.get("date") or ""),
                    "open": float(b["open"]),
                    "high": float(b["high"]),
                    "low": float(b["low"]),
                    "close": float(b["close"]),
                    "volume": float(b.get("volume", 0.0) or 0.0),
                }
                for b in decision_bars
            ]
        )
        df.attrs["market"] = mkt_code
        df.attrs["interval"] = sess.interval
        df.attrs["periods_per_year"] = periods_per_year_for(mkt_code, sess.interval)

        available = get_available_strategies()
        strat_meta = available.get(sess.strategy_id, available["chanlun_structure"])
        params = {**strat_meta["default_params"], **_parse_json(sess.strategy_params_json, {})}
        strategy = strat_meta["class"](**params)
        sig_series = strategy.generate_signals(df)
        raw_sig = int(sig_series.iloc[-1]) if len(sig_series) > 0 else 0

        is_new_bar = exec_label != sess.last_bar_label
        spec = resolve_market_execution_spec(sess.symbol)
        volume = float(exec_bar.get("volume") or 0.0)
        last_buy = next((t.bar_label for t in reversed(trades) if t.action == "BUY"), None)
        sellable = (
            volume > 0 and exec_open_p > 0
            and not is_limit_locked(exec_bar, sig_close_p, spec, "SELL")
            and (not spec.t_plus_one or (last_buy and last_buy[:10] != exec_label[:10]))
        )
        sold_this_bar = 0.0

        def sell_leg(desired: float) -> Dict[str, Any]:
            remaining = max(0.0, volume * spec.max_bar_volume_pct - sold_this_bar)
            size = min(desired, round_sell_quantity(remaining, spec)) if sellable else 0.0
            return compute_leg_execution(
                side="SELL", desired_qty=size, raw_exec_price=exec_open_p, bar_volume=volume, spec=spec,
            )

        now = _utcnow_naive()
        event_note = (
            f"执行 bar {exec_label}（开盘 {exec_open_p:.4f}）/ 决策 bar {decision_label}"
            f"（收盘 {sig_close_p:.4f}，信号 {raw_sig}）"
        )

        if is_new_bar and sess.cooldown_remaining > 0 and sess.position_qty <= 0:
            sess.cooldown_remaining = max(0, int(sess.cooldown_remaining) - 1)

        # Position mark-to-market & exit/partial checks.
        # Triggers are decided on the DECISION bar close (完全已知), fills happen at the
        # EXECUTION bar open, so no fill can ever use its own bar's close.
        if is_new_bar and sess.position_qty > 0:
            sess.peak_since_entry = max(float(sess.peak_since_entry or 0.0), sig_high_p, sig_close_p)
            unrealized_pct = (sig_close_p - float(sess.avg_entry_price)) / max(float(sess.avg_entry_price), 1e-9)
            dd_from_peak = (float(sess.peak_since_entry) - sig_close_p) / max(float(sess.peak_since_entry), 1e-9)

            # T1 partial take-profit
            if (
                sess.partial_tp_pct
                and not sess.partial_taken
                and unrealized_pct >= float(sess.partial_tp_pct)
            ):
                partial = sell_leg(round_sell_quantity(float(sess.position_qty) * 0.5, spec))
                sell_qty = partial["qty"]
                if sell_qty > 0 and float(sess.position_qty) - sell_qty >= spec.min_buy_qty:
                    sold_this_bar += sell_qty
                    fill_p, rev, fee = partial["fill_price"], partial["notional"], partial["fee"]
                    pnl = rev - (sell_qty * float(sess.avg_entry_price)) - fee
                    pnl_pct = (pnl / max(sell_qty * float(sess.avg_entry_price), 1e-9)) * 100.0
                    sess.cash = round(float(sess.cash) + rev - fee, 4)
                    sess.position_qty = round(float(sess.position_qty) - sell_qty, 8)
                    sess.partial_taken = True
                    sess.breakeven_stop_active = True
                    eq_now = round(float(sess.cash) + float(sess.position_qty) * close_p, 4)
                    t_row = ShadowTrade(
                        session_id=sess.id,
                        symbol=sess.symbol,
                        action="SELL_PARTIAL",
                        bar_label=bar_label,
                        price=fill_p,
                        quantity=sell_qty,
                        fee=fee,
                        notional=round(rev, 4),
                        pnl=round(pnl, 4),
                        pnl_pct=round(pnl_pct, 2),
                        equity_after=eq_now,
                        reason=f"触及 T1 分批止盈（+{float(sess.partial_tp_pct)*100:.1f}%），锁定 50% 利润并上移止损至保本位",
                    )
                    db.add(t_row)
                    trades.append(t_row)
                    event_note = f"影子盘 {bar_label} 触发 T1 分批止盈"

            exit_action: Optional[str] = None
            exit_reason: Optional[str] = None
            if sess.breakeven_stop_active and sig_close_p <= float(sess.avg_entry_price):
                exit_action, exit_reason = "SELL_STOP", "触发保本止损位"
            elif sess.stop_loss_pct and unrealized_pct <= -float(sess.stop_loss_pct):
                exit_action, exit_reason = "SELL_STOP", f"触发硬止损（-{float(sess.stop_loss_pct)*100:.1f}%）"
            elif sess.trailing_stop_pct and dd_from_peak >= float(sess.trailing_stop_pct):
                exit_action, exit_reason = "SELL_STOP", f"触发追踪止损（自高点回撤 {dd_from_peak*100:.2f}%）"
            elif sess.take_profit_pct and unrealized_pct >= float(sess.take_profit_pct):
                exit_action, exit_reason = "SELL_EXIT", f"触及止盈目标（+{float(sess.take_profit_pct)*100:.1f}%）"
            elif raw_sig == -1 and is_new_bar:
                exit_action, exit_reason = "SELL_EXIT", "策略产生平仓/卖出信号"

            exit_leg = sell_leg(float(sess.position_qty)) if exit_action else None
            if exit_leg and exit_leg["qty"] > 0:
                qty = exit_leg["qty"]
                fill_p, rev, fee = exit_leg["fill_price"], exit_leg["notional"], exit_leg["fee"]
                pnl = rev - (qty * float(sess.avg_entry_price)) - fee
                pnl_pct = (pnl / max(qty * float(sess.avg_entry_price), 1e-9)) * 100.0
                sess.cash = round(float(sess.cash) + rev - fee, 4)
                sess.position_qty = round(float(sess.position_qty) - qty, 8)
                if sess.position_qty <= 0:
                    sess.avg_entry_price = 0.0
                    sess.peak_since_entry = 0.0
                    sess.partial_taken = False
                    sess.breakeven_stop_active = False
                    sess.cooldown_remaining = int(sess.cooldown_bars)
                else:
                    exit_action = "SELL_PARTIAL"
                    exit_reason = f"{exit_reason}，成交量限制，剩余 {sess.position_qty}"
                eq_now = round(float(sess.cash) + float(sess.position_qty) * close_p, 4)
                t_row = ShadowTrade(
                    session_id=sess.id,
                    symbol=sess.symbol,
                    action=exit_action,
                    bar_label=bar_label,
                    price=fill_p,
                    quantity=qty,
                    fee=fee,
                    notional=round(rev, 4),
                    pnl=round(pnl, 4),
                    pnl_pct=round(pnl_pct, 2),
                    equity_after=eq_now,
                    reason=exit_reason,
                )
                db.add(t_row)
                trades.append(t_row)
                event_note = f"影子盘 {bar_label} 平仓：{exit_reason}（盈亏 {pnl:+.2f}）"

        # Entry check when flat: signal from the decision bar close, fill at exec bar open
        elif (raw_sig == 1 and is_new_bar and int(sess.cooldown_remaining) == 0
              and not is_limit_locked(exec_bar, sig_close_p, spec, "BUY")):
            entry = next_open_entry(cash=float(sess.cash), price=exec_open_p, volume=volume, spec=spec)
            if entry and entry["qty"] > 0 and entry["notional"] >= spec.min_notional:
                qty, fill_p = entry["qty"], entry["fill_price"]
                cost, fee = entry["notional"], entry["fee"]
                if float(sess.cash) >= cost + fee:
                    sess.cash = round(float(sess.cash) - cost - fee, 4)
                    sess.position_qty = qty
                    # Cost basis includes the BUY commission so a later round-trip PnL
                    # is net of both fees (same convention as journal.py:219-223).
                    sess.avg_entry_price = round((cost + fee) / max(qty, 1e-9), 8)
                    sess.peak_since_entry = fill_p
                    sess.partial_taken = False
                    sess.breakeven_stop_active = False
                    eq_now = round(float(sess.cash) + qty * close_p, 4)
                    t_row = ShadowTrade(
                        session_id=sess.id,
                        symbol=sess.symbol,
                        action="BUY",
                        bar_label=bar_label,
                        price=fill_p,
                        quantity=qty,
                        fee=fee,
                        notional=round(cost, 4),
                        pnl=None,
                        pnl_pct=None,
                        equity_after=eq_now,
                        reason=f"策略 {sess.strategy_id} 闭合 K 线触发买入信号",
                    )
                    db.add(t_row)
                    trades.append(t_row)
                    event_note = f"影子盘 {bar_label} 模拟建仓 {qty} @ {fill_p:.4f}"

        # Mark-to-market equity & peak/drawdown update
        equity = round(float(sess.cash) + float(sess.position_qty) * close_p, 4)
        sess.current_equity = equity
        sess.peak_equity = max(float(sess.peak_equity or sess.initial_capital), equity)
        cur_dd_pct = ((float(sess.peak_equity) - equity) / max(float(sess.peak_equity), 1e-9)) * 100.0
        sess.max_drawdown_pct = max(float(sess.max_drawdown_pct or 0.0), round(cur_dd_pct, 2))
        sess.last_bar_label = bar_label
        sess.last_signal = raw_sig
        sess.last_checked_at = now
        sess.last_note = event_note[:250]

        # Non-negotiable Mortality Engineering check.
        # NOTE (deliberate exception to NEXT_OPEN): the mortality ceiling is measured on the
        # execution bar close, and the forced liquidation is booked at that same close with
        # slippage. This is an operational kill, not a strategy signal, and the engine has no
        # further bar available in this step. It is pessimistic-neutral vs. the previous
        # behaviour and never creates an entry at an already-known future price.
        killed = False
        if float(sess.max_drawdown_pct) >= float(sess.max_allowed_dd_pct):
            killed = True
            if sess.position_qty > 0:
                qty = float(sess.position_qty)
                # Terminal valuation only, not a market order or an ordinary strategy fill.
                terminal = compute_leg_execution(
                    side="SELL", desired_qty=qty, raw_exec_price=close_p,
                    bar_volume=volume, spec=spec, enforce_volume_cap=False,
                )
                fill_p, rev, fee = terminal["fill_price"], terminal["notional"], terminal["fee"]
                pnl = rev - (qty * float(sess.avg_entry_price)) - fee
                pnl_pct = (pnl / max(qty * float(sess.avg_entry_price), 1e-9)) * 100.0
                sess.cash = round(float(sess.cash) + rev - fee, 4)
                sess.position_qty = 0.0
                sess.current_equity = float(sess.cash)
                t_kill = ShadowTrade(
                    session_id=sess.id,
                    symbol=sess.symbol,
                    action="SELL_MORTALITY",
                    bar_label=bar_label,
                    price=fill_p,
                    quantity=qty,
                    fee=fee,
                    notional=round(rev, 4),
                    pnl=round(pnl, 4),
                    pnl_pct=round(pnl_pct, 2),
                    equity_after=float(sess.current_equity),
                    reason=f"触及策略淘汰最大回撤线（{sess.max_drawdown_pct:.2f}% >= {sess.max_allowed_dd_pct:.2f}%），强制清仓停机",
                )
                db.add(t_kill)
                trades.append(t_kill)
            cause = f"回撤达 {sess.max_drawdown_pct:.2f}%，突破硬淘汰线 {sess.max_allowed_dd_pct:.2f}%"
            sess.status = "KILLED_BY_MORTALITY"
            sess.last_note = f"策略已淘汰下线：{cause}"
            _write_mortality_obituary(sess, trades, cause)

        db.commit()
        db.refresh(sess)
        refreshed_trades = (
            db.query(ShadowTrade).filter_by(session_id=sess.id).order_by(ShadowTrade.id.asc()).all()
        )
        return {
            "stepped": True,
            "killed_by_mortality": killed,
            "event_note": sess.last_note,
            "session": _serialize_session(sess, refreshed_trades, include_trades=True),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def step_all_running_shadow_sessions(force_refresh: bool = False) -> Dict[str, Any]:
    ensure_shadow_tables()
    db = SessionLocal()
    try:
        ids = [r[0] for r in db.query(ShadowSession.id).filter_by(status="RUNNING").all()]
    finally:
        db.close()

    results = []
    for sid in ids:
        try:
            res = step_shadow_session(sid, force_refresh=force_refresh)
            results.append({"session_id": sid, "ok": True, "killed": res.get("killed_by_mortality", False)})
        except Exception as exc:
            logger.warning("Shadow session %s step failed: %s", sid, exc)
            results.append({"session_id": sid, "ok": False, "error": str(exc)})
    return {"processed": len(results), "results": results}


def list_shadow_sessions(*, include_archived: bool = False) -> Dict[str, Any]:
    ensure_shadow_tables()
    db = SessionLocal()
    try:
        all_sessions = (
            db.query(ShadowSession)
            .order_by(ShadowSession.created_at.desc(), ShadowSession.id.desc())
            .all()
        )
        killed_total_ever = sum(1 for s in all_sessions if s.status == "KILLED_BY_MORTALITY")
        sessions = (
            all_sessions
            if include_archived
            else [s for s in all_sessions if not getattr(s, "is_archived", False)]
        )
        items = []
        for s in sessions:
            trades = db.query(ShadowTrade).filter_by(session_id=s.id).order_by(ShadowTrade.id.asc()).all()
            items.append(_serialize_session(s, trades, include_trades=False))
        return {
            "count": len(items),
            "running_count": sum(1 for i in items if i["status"] == "RUNNING"),
            "killed_count": killed_total_ever,
            "archived_count": sum(1 for s in all_sessions if getattr(s, "is_archived", False)),
            "graduation_ready_count": sum(1 for i in items if i["stats"]["graduation_ready"]),
            "sessions": items,
        }
    finally:
        db.close()


def get_shadow_session_detail(session_id: int) -> Dict[str, Any]:
    ensure_shadow_tables()
    db = SessionLocal()
    try:
        sess = db.query(ShadowSession).filter_by(id=session_id).first()
        if sess is None:
            raise LookupError("影子盘会话不存在。")
        trades = db.query(ShadowTrade).filter_by(session_id=sess.id).order_by(ShadowTrade.id.desc()).all()
        return _serialize_session(sess, list(reversed(trades)), include_trades=True)
    finally:
        db.close()


def update_shadow_session_status(session_id: int, status: str) -> Dict[str, Any]:
    ensure_shadow_tables()
    st = (status or "").strip().upper()
    if st not in ("RUNNING", "PAUSED", "GRADUATED"):
        raise ValueError("status 仅支持 RUNNING、PAUSED 或 GRADUATED。")
    db = SessionLocal()
    try:
        sess = db.query(ShadowSession).filter_by(id=session_id).first()
        if sess is None:
            raise LookupError("影子盘会话不存在。")
        if sess.status == "KILLED_BY_MORTALITY":
            raise ValueError("已触及淘汰线的策略不可复活重启（Mortality Engineering 铁律），请参考墓碑复盘并迭代新参数后新建会话。")
        trades = db.query(ShadowTrade).filter_by(session_id=sess.id).order_by(ShadowTrade.id.asc()).all()
        if st == "GRADUATED":
            stats = _compute_session_stats(sess, trades)
            if not stats["graduation_ready"]:
                win_rate_text = (
                    f"{stats['win_rate_pct']:.2f}%"
                    if stats["win_rate_pct"] is not None
                    else f"样本不足（<{MIN_WIN_RATE_SAMPLES} 笔）"
                )
                raise ValueError(
                    f"未满足客观毕业标准（当前成交 {stats['trade_count']}/{stats['effective_min_graduation_trades']} 笔、"
                    f"净收益 {stats['total_return_pct']:+.2f}%、胜率 {win_rate_text}），禁止手动越权标记为已毕业！"
                )
        sess.status = st
        db.commit()
        db.refresh(sess)
        return _serialize_session(sess, trades, include_trades=False)
    finally:
        db.close()


def delete_shadow_session(session_id: int) -> Dict[str, Any]:
    """Append-only soft archive: hides session from active list while preserving 100% of trades & obituaries."""
    ensure_shadow_tables()
    db = SessionLocal()
    try:
        sess = db.query(ShadowSession).filter_by(id=session_id).first()
        if sess is None:
            raise LookupError("影子盘会话不存在。")
        sess.is_archived = True
        sess.archived_at = _utcnow_naive()
        if sess.status == "RUNNING":
            sess.status = "ARCHIVED"
        db.commit()
        return {
            "deleted": True,
            "archived": True,
            "preserved_in_ledger": True,
            "session_id": session_id,
        }
    finally:
        db.close()
