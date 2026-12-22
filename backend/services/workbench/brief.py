"""Today’s brief from market, ledger, strategy and event data."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from sqlalchemy import text

from models.local_job import LocalResearchJob

from .catalog import (
    DEFAULT_CORE_WATCH_UNIVERSE,
    CANONICAL_STRATEGY_FAMILIES,
    _PRIORITY_ORDER,
    _CANCELLABLE_STATUSES,
)
from .market_analysis import _utc_iso_now, _infer_instrument_info, _analyze_closed_bars


class BriefMixin:
    # -----------------------------------------------------------------------
    # Endpoint 1: GET /api/v2/today/brief
    # -----------------------------------------------------------------------

    def _build_macro_pulse(
        self,
        bars_map: Mapping[str, List[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        specs = (
            ("SPY", ("SPY",), "S&P 500 (SPY)", "标普 500 ETF"),
            ("QQQ", ("QQQ", "^NDX"), "Nasdaq 100 (QQQ)", "纳指 100"),
            ("VIX", ("^VIX", "VIX"), "CBOE VIX", "恐慌指数 VIX"),
            ("US10Y", ("^TNX", "US10Y"), "US 10Y Yield", "美债 10Y 收益率"),
        )
        pulse: List[Dict[str, Any]] = []
        for key, candidates, label, label_zh in specs:
            chosen_sym: Optional[str] = None
            chosen_bars: List[Dict[str, Any]] = []
            for cand in candidates:
                if bars_map.get(cand):
                    chosen_sym = cand
                    chosen_bars = bars_map[cand]
                    break

            if not chosen_bars or chosen_sym is None:
                pulse.append(
                    {
                        "key": key,
                        "symbol": candidates[0],
                        "label": label,
                        "label_zh": label_zh,
                        "value": None,
                        "change_pct": None,
                        "sparkline": [],
                        "source": "UNAVAILABLE_LOCAL",
                        "status": "UNAVAILABLE_LOCAL",
                        "as_of_date": None,
                        "is_live": False,
                    }
                )
                continue

            stats = _analyze_closed_bars(chosen_bars, symbol=chosen_sym, market="US")
            pulse.append(
                {
                    "key": key,
                    "symbol": chosen_sym,
                    "label": label,
                    "label_zh": label_zh,
                    "value": stats["price"],
                    "change_pct": stats["change_pct"],
                    "sparkline": stats["sparkline"],
                    "source": stats["source_id"] or "local_parquet",
                    "status": "OK" if stats["price"] is not None else "UNAVAILABLE_LOCAL",
                    "as_of_date": stats["as_of_date"],
                    "is_live": False,
                }
            )
        return pulse

    def _build_ledger_summary(self, tables: set[str]) -> Dict[str, Any]:
        """Strict per-book non-aggregated ledger summary (zero cross-book sums)."""

        def _empty_book(book_type: str) -> Dict[str, Any]:
            return {
                "book_type": book_type,
                "account_count": 0,
                "total_equity": None,
                "available_cash": None,
                "holdings_value": None,
                "unrealized_pnl": None,
                "currency": "USD",
                "status": "EMPTY",
                "live_execution_locked_off": True,
            }

        local_paper = _empty_book("LOCAL_PAPER")
        manual_imported = _empty_book("MANUAL_IMPORTED")
        broker_readonly = _empty_book("BROKER_READONLY")

        if "broker_accounts" not in tables:
            return {
                "live_execution_locked_off": True,
                "cross_book_sum_forbidden": True,
                "local_paper": local_paper,
                "manual_imported": manual_imported,
                "broker_readonly": broker_readonly,
            }

        from models.trading import AccountSnapshot, BrokerAccount

        db = self._open_session()
        try:
            accounts = db.query(BrokerAccount).order_by(BrokerAccount.id.asc()).all()
            latest_snaps: Dict[int, AccountSnapshot] = {}
            if "account_snapshots" in tables and accounts:
                acct_ids = [int(a.id) for a in accounts]
                snaps = (
                    db.query(AccountSnapshot)
                    .filter(AccountSnapshot.account_id.in_(acct_ids))
                    .order_by(AccountSnapshot.id.asc())
                    .all()
                )
                for snap in snaps:
                    latest_snaps[int(snap.account_id)] = snap

            buckets: Dict[str, List[Tuple[BrokerAccount, Optional[AccountSnapshot]]]] = {
                "local_paper": [],
                "manual_imported": [],
                "broker_readonly": [],
            }
            for acct in accounts:
                broker_key = str(acct.broker or "").strip().lower()
                access_key = str(acct.access_mode or "").strip().upper()
                snap = latest_snaps.get(int(acct.id))
                if broker_key == "local_paper":
                    buckets["local_paper"].append((acct, snap))
                elif broker_key == "manual_imported" or access_key == "MANUAL_LEDGER":
                    buckets["manual_imported"].append((acct, snap))
                else:
                    buckets["broker_readonly"].append((acct, snap))

            def _summarize_bucket(book_type: str, items: List[Tuple[BrokerAccount, Optional[AccountSnapshot]]]) -> Dict[str, Any]:
                if not items:
                    return _empty_book(book_type)
                with_snaps = [snap for _, snap in items if snap is not None]
                currencies = {str(s.base_currency or "USD").upper() for s in with_snaps}
                # Only sum within the SAME book AND same base currency; mixed currencies stay honest None
                if with_snaps and len(currencies) == 1:
                    ccy = next(iter(currencies))
                    total_eq = round(sum(float(s.total_equity or 0.0) for s in with_snaps), 2)
                    avail_cash = round(sum(float(s.available_cash or 0.0) for s in with_snaps), 2)
                    hold_val = round(sum(float(s.holdings_value or 0.0) for s in with_snaps), 2)
                    upnl = round(sum(float(s.unrealized_pnl or 0.0) for s in with_snaps), 2)
                else:
                    ccy = next(iter(currencies)) if len(currencies) == 1 else "MULTI"
                    total_eq = None
                    avail_cash = None
                    hold_val = None
                    upnl = None

                return {
                    "book_type": book_type,
                    "account_count": len(items),
                    "total_equity": total_eq,
                    "available_cash": avail_cash,
                    "holdings_value": hold_val,
                    "unrealized_pnl": upnl,
                    "currency": ccy,
                    "status": "ACTIVE" if with_snaps else "NO_SNAPSHOT",
                    "live_execution_locked_off": True,
                }

            local_paper = _summarize_bucket("LOCAL_PAPER", buckets["local_paper"])
            manual_imported = _summarize_bucket("MANUAL_IMPORTED", buckets["manual_imported"])
            broker_readonly = _summarize_bucket("BROKER_READONLY", buckets["broker_readonly"])
        finally:
            db.close()

        return {
            "live_execution_locked_off": True,
            "cross_book_sum_forbidden": True,
            "local_paper": local_paper,
            "manual_imported": manual_imported,
            "broker_readonly": broker_readonly,
        }

    def _build_strategy_health(self, tables: set[str]) -> Dict[str, Any]:
        validated_count = 0
        eliminated_count = 0
        revoked_count = 0
        active_local_jobs = 0
        running_jobs = 0
        queued_offline_jobs = 0

        db = self._open_session()
        try:
            if "strategy_versions" in tables:
                from models.strategy_registry import StrategyVersion

                validated_count += int(
                    db.query(StrategyVersion)
                    .filter(
                        StrategyVersion.lifecycle_state.in_(
                            ("VALIDATED", "SHADOW_RUNNING", "SHADOW_PASSED", "APPROVED_LIVE")
                        )
                    )
                    .count()
                )
                revoked_count += int(
                    db.query(StrategyVersion)
                    .filter(StrategyVersion.lifecycle_state.in_(("PAUSED_DRIFT", "RETIRED")))
                    .count()
                )

            if "engine_strategy_versions" in tables:
                from models.engine_models import EngineStrategyVersion

                validated_count += int(
                    db.query(EngineStrategyVersion)
                    .filter(
                        EngineStrategyVersion.is_archived.is_(False),
                        EngineStrategyVersion.verdict == "PASS",
                        EngineStrategyVersion.lifecycle_status != "RETIRED",
                    )
                    .count()
                )
                eliminated_count += int(
                    db.query(EngineStrategyVersion)
                    .filter(EngineStrategyVersion.verdict == "REJECT")
                    .count()
                )
                revoked_count += int(
                    db.query(EngineStrategyVersion)
                    .filter(EngineStrategyVersion.lifecycle_status == "RETIRED")
                    .count()
                )

            if "strategy_experiments" in tables:
                from models.strategy_registry import StrategyExperiment

                eliminated_count += int(
                    db.query(StrategyExperiment)
                    .filter(StrategyExperiment.status == "ELIMINATED")
                    .count()
                )

            if "strategy_validations" in tables:
                from models.strategy_registry import StrategyValidationReport

                eliminated_count += int(
                    db.query(StrategyValidationReport)
                    .filter(
                        StrategyValidationReport.overall_status.in_(
                            ("REJECTED", "HOLDOUT_CONTAMINATED")
                        )
                    )
                    .count()
                )

            if "strategy_approvals" in tables:
                from models.strategy_registry import StrategyApproval

                revoked_count += int(
                    db.query(StrategyApproval)
                    .filter(StrategyApproval.revoked_at.is_not(None))
                    .count()
                )

            if "retirement_obituaries" in tables:
                cnt_row = db.execute(text("SELECT COUNT(*) FROM retirement_obituaries")).fetchone()
                if cnt_row and cnt_row[0]:
                    eliminated_count += int(cnt_row[0])

            if "local_research_jobs" in tables:
                active_local_jobs = int(
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.status.in_(tuple(_CANCELLABLE_STATUSES)))
                    .count()
                )
                running_jobs = int(
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.status == "RUNNING")
                    .count()
                )
                queued_offline_jobs = int(
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.status == "QUEUED_OFFLINE_WAITING_NETWORK")
                    .count()
                )
        finally:
            db.close()

        return {
            "validated_count": validated_count,
            "total_families": len(CANONICAL_STRATEGY_FAMILIES),
            "eliminated_count": eliminated_count,
            "revoked_count": revoked_count,
            "active_local_jobs": active_local_jobs,
            "running_jobs": running_jobs,
            "queued_offline_jobs": queued_offline_jobs,
        }

    def _collect_db_deltas(
        self,
        tables: set[str],
        latest_prices: Mapping[str, Optional[float]],
    ) -> List[Dict[str, Any]]:
        deltas: List[Dict[str, Any]] = []
        db = self._open_session()
        try:
            if "engine_formal_signals" in tables:
                from models.engine_models import EngineFormalSignal

                rows = (
                    db.query(EngineFormalSignal)
                    .filter(EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE")))
                    .order_by(EngineFormalSignal.id.desc())
                    .limit(12)
                    .all()
                )
                for sig in rows:
                    is_risk = str(sig.action or "").upper() == "RISK_STOP"
                    sym = str(sig.symbol or "").upper()
                    deltas.append(
                        {
                            "id": f"delta:formal_signal:{sig.signal_uid}",
                            "priority": "P0" if is_risk else "P1",
                            "category": "RISK_STOP" if is_risk else "FORMAL_SIGNAL",
                            "symbol": sym,
                            "title": f"{sym} · {sig.strategy_name_zh} ({sig.action})",
                            "summary": str(sig.reason_zh or f"{sig.classification} · {sig.timeframe} @ {sig.bar_date}"),
                            "target_workspace": f"/stock/{sym}?rightTab=strategy",
                            "read": False,
                            "as_of_date": str(sig.bar_date or "")[:10] or None,
                        }
                    )

            if "trade_plans" in tables:
                from models.signal import TradePlan

                plans = (
                    db.query(TradePlan)
                    .filter(TradePlan.status.in_(("PENDING", "EXPIRED")))
                    .order_by(TradePlan.id.desc())
                    .limit(12)
                    .all()
                )
                for plan in plans:
                    sym = str(plan.symbol or "").upper()
                    cur_px = latest_prices.get(sym)
                    if str(plan.status).upper() == "EXPIRED":
                        deltas.append(
                            {
                                "id": f"delta:plan_expired:{plan.id}",
                                "priority": "P1",
                                "category": "PLAN_EXPIRED",
                                "symbol": sym,
                                "title": f"{sym} 交易计划已到期",
                                "summary": f"原计划入场 {plan.entry_price:.2f} / 止损 {plan.stop_loss:.2f} 已过期，需复盘归档。",
                                "target_workspace": f"/stock/{sym}?rightTab=plan&plan_id={plan.id}",
                                "read": False,
                                "as_of_date": plan.expiry_date,
                            }
                        )
                    elif cur_px is not None:
                        if str(plan.side or "BUY").upper() == "BUY" and cur_px <= float(plan.stop_loss):
                            deltas.append(
                                {
                                    "id": f"delta:plan_stop:{plan.id}",
                                    "priority": "P0",
                                    "category": "PLAN_INVALIDATION",
                                    "symbol": sym,
                                    "title": f"{sym} 跌破计划止损 ({plan.stop_loss:.2f})",
                                    "summary": f"最新收盘价 {cur_px:.2f} <= 止损位 {plan.stop_loss:.2f}，触发计划失效核验。",
                                    "target_workspace": f"/stock/{sym}?rightTab=plan&plan_id={plan.id}",
                                    "read": False,
                                    "as_of_date": None,
                                }
                            )
                        elif str(plan.side or "BUY").upper() == "BUY" and cur_px >= float(plan.target_1):
                            deltas.append(
                                {
                                    "id": f"delta:plan_tp1:{plan.id}",
                                    "priority": "P0",
                                    "category": "PLAN_TARGET_HIT",
                                    "symbol": sym,
                                    "title": f"{sym} 触及计划目标位 T1 ({plan.target_1:.2f})",
                                    "summary": f"最新收盘价 {cur_px:.2f} >= T1 {plan.target_1:.2f}，请核验兑现或移动止损。",
                                    "target_workspace": f"/stock/{sym}?rightTab=plan&plan_id={plan.id}",
                                    "read": False,
                                    "as_of_date": None,
                                }
                            )

            if "strategy_drift_events" in tables:
                from models.strategy_registry import StrategyDriftEvent

                drifts = (
                    db.query(StrategyDriftEvent)
                    .filter(StrategyDriftEvent.severity.in_(("CRITICAL_AUTO_PAUSED", "WARN")))
                    .order_by(StrategyDriftEvent.id.desc())
                    .limit(6)
                    .all()
                )
                for ev in drifts:
                    is_crit = str(ev.severity).upper() == "CRITICAL_AUTO_PAUSED"
                    deltas.append(
                        {
                            "id": f"delta:drift:{ev.id}",
                            "priority": "P0" if is_crit else "P1",
                            "category": "STRATEGY_DRIFT",
                            "symbol": str(ev.symbol or "").upper() or None,
                            "title": f"策略漂移告警 · {ev.strategy_id} ({ev.severity})",
                            "summary": str(ev.detail_zh or "前向表现偏离历史样本外基线"),
                            "target_workspace": "/strategy",
                            "read": False,
                            "as_of_date": ev.created_at.strftime("%Y-%m-%d") if ev.created_at else None,
                        }
                    )

            if "strategy_validations" in tables:
                from models.strategy_registry import StrategyValidationReport

                rejected_vals = (
                    db.query(StrategyValidationReport)
                    .filter(
                        StrategyValidationReport.overall_status.in_(
                            ("REJECTED", "HOLDOUT_CONTAMINATED")
                        )
                    )
                    .order_by(StrategyValidationReport.id.desc())
                    .limit(4)
                    .all()
                )
                for rep in rejected_vals:
                    deltas.append(
                        {
                            "id": f"delta:validation:{rep.id}",
                            "priority": "P1",
                            "category": "VALIDATION_REJECTED",
                            "symbol": str(rep.symbol or "").upper() or None,
                            "title": f"策略验证未通过 · {rep.strategy_id} ({rep.overall_status})",
                            "summary": str(rep.recommendation_zh or f"已拦截正式上线（通过阶段 {rep.passed_stages_count}/12）"),
                            "target_workspace": "/strategy",
                            "read": False,
                            "as_of_date": rep.created_at.strftime("%Y-%m-%d") if rep.created_at else None,
                        }
                    )

            if "trade_signals" in tables:
                from models.signal import TradeSignal

                t_sigs = (
                    db.query(TradeSignal)
                    .filter(TradeSignal.status == "ACTIVE")
                    .order_by(TradeSignal.id.desc())
                    .limit(6)
                    .all()
                )
                for ts in t_sigs:
                    sym = str(ts.symbol or "").upper()
                    is_exit = str(ts.signal_type or "").upper() == "RISK_EXIT"
                    deltas.append(
                        {
                            "id": f"delta:trade_signal:{ts.id}",
                            "priority": "P0" if is_exit else "P1",
                            "category": "RISK_EXIT" if is_exit else "OPPORTUNITY_SIGNAL",
                            "symbol": sym,
                            "title": str(ts.title or f"{sym} · {ts.signal_type}"),
                            "summary": str(ts.rationale or "")[:240],
                            "target_workspace": f"/stock/{sym}?rightTab=strategy",
                            "read": False,
                            "as_of_date": ts.created_at.strftime("%Y-%m-%d") if ts.created_at else None,
                        }
                    )

            if "investment_hypotheses" in tables:
                col_rows = db.execute(text("PRAGMA table_info(investment_hypotheses)")).fetchall()
                col_names = {str(r[1]) for r in col_rows}
                id_col = "hypothesis_id" if "hypothesis_id" in col_names else "id"
                thesis_col = "thesis_markdown" if "thesis_markdown" in col_names else "thesis_text"
                date_col = "expires_at_utc" if "expires_at_utc" in col_names else "created_at_utc"
                rows = db.execute(
                    text(
                        f"SELECT {id_col}, symbol, status, {thesis_col}, {date_col} "
                        "FROM investment_hypotheses "
                        "WHERE status IN ('INVALIDATED', 'WARNING', 'EXPIRED') "
                        "ORDER BY created_at_utc DESC LIMIT 6"
                    )
                ).fetchall()
                for h_id, h_sym, h_status, h_thesis, h_exp in rows:
                    sym = str(h_sym or "").upper()
                    st = str(h_status or "").upper()
                    deltas.append(
                        {
                            "id": f"delta:hypothesis:{h_id}",
                            "priority": "P0" if st == "INVALIDATED" else "P1",
                            "category": "HYPOTHESIS_ALERT",
                            "symbol": sym,
                            "title": f"{sym} 投资假设状态变更 ({st})",
                            "summary": str(h_thesis or "")[:180],
                            "target_workspace": f"/stock/{sym}?rightTab=plan&hypothesis_id={h_id}",
                            "read": False,
                            "as_of_date": str(h_exp or "")[:10] or None,
                        }
                    )
        finally:
            db.close()

        return deltas

    def get_today_brief(self) -> Dict[str, Any]:
        """Build Delta-First Morning Brief strictly from local closed bars and SQLite DB."""
        tables = self._existing_tables()
        local_manifests = self._discover_local_manifest_entries(interval="1d")

        # Combine default core watch universe + local Parquet symbols + macro probes
        probe_symbols: List[str] = list(DEFAULT_CORE_WATCH_UNIVERSE)
        for sym in sorted(local_manifests.keys()):
            if sym not in probe_symbols:
                probe_symbols.append(sym)
        for macro_sym in ("^VIX", "VIX", "^TNX", "US10Y", "^NDX"):
            if macro_sym not in probe_symbols:
                probe_symbols.append(macro_sym)

        bars_map = self._load_closed_bars_map(probe_symbols, timeframe="1d")

        # Objective market regime derived from SPY (fallback QQQ) closed bars
        market_regime: Dict[str, Any] = {
            "code": "UNAVAILABLE",
            "trend": "UNAVAILABLE",
            "volatility": "UNAVAILABLE",
            "label_zh": "本地基准数据不足（SPY/QQQ 缺失或未满 20 根收盘 K 线）",
            "benchmark_symbol": None,
            "as_of_date": None,
            "bars_used": 0,
            "evidence": {},
        }
        for bench in ("SPY", "QQQ"):
            bench_bars = bars_map.get(bench)
            if bench_bars:
                bench_stats = _analyze_closed_bars(bench_bars, symbol=bench, market="US")
                if bench_stats["regime"]["code"] != "UNAVAILABLE":
                    market_regime = dict(bench_stats["regime"])
                    market_regime["benchmark_symbol"] = bench
                    break
                if market_regime["bars_used"] == 0 and bench_stats["bars_count"] > 0:
                    market_regime = dict(bench_stats["regime"])
                    market_regime["benchmark_symbol"] = bench

        macro_pulse = self._build_macro_pulse(bars_map)

        # Analyze watched + local disk symbols for price/breakout deltas
        watch_symbols: List[str] = list(DEFAULT_CORE_WATCH_UNIVERSE)
        for sym in sorted(local_manifests.keys()):
            if sym not in watch_symbols and not sym.startswith("^"):
                watch_symbols.append(sym)

        latest_prices: Dict[str, Optional[float]] = {}
        bar_deltas: List[Dict[str, Any]] = []
        for sym in watch_symbols:
            sym_bars = bars_map.get(sym)
            if not sym_bars:
                continue
            info = _infer_instrument_info(sym)
            stats = _analyze_closed_bars(sym_bars, symbol=sym, market=info["market"])
            latest_prices[sym] = stats["price"]
            chg = stats["change_pct"]
            as_of_d = stats["as_of_date"]

            if chg is not None and chg <= -5.0:
                bar_deltas.append(
                    {
                        "id": f"delta:drawdown:{sym}:{as_of_d}",
                        "priority": "P0",
                        "category": "RISK_DRAWDOWN",
                        "symbol": sym,
                        "title": f"{sym} 单日收盘大跌 {chg:.2f}%",
                        "summary": f"收盘价 {stats['price']}，请核验持仓风控与止损条件（ATR%={stats['atr_pct']}）。",
                        "target_workspace": f"/stock/{sym}",
                        "read": False,
                        "as_of_date": as_of_d,
                    }
                )
            elif chg is not None and abs(chg) >= 3.5:
                direction_zh = "上涨" if chg > 0 else "回调"
                bar_deltas.append(
                    {
                        "id": f"delta:move:{sym}:{as_of_d}",
                        "priority": "P1",
                        "category": "PRICE_MOVE",
                        "symbol": sym,
                        "title": f"{sym} 收盘显著{direction_zh} {chg:+.2f}%",
                        "summary": f"最新收盘 {stats['price']}，体制：{stats['regime']['label_zh']}。",
                        "target_workspace": f"/stock/{sym}",
                        "read": False,
                        "as_of_date": as_of_d,
                    }
                )

            if stats["squeeze_released"] or stats["breakout_triggered"]:
                tag = "TTM 波动率挤压释放" if stats["squeeze_released"] else "突破 20D 唐奇安上轨"
                bar_deltas.append(
                    {
                        "id": f"delta:breakout:{sym}:{as_of_d}",
                        "priority": "P1",
                        "category": "BREAKOUT",
                        "symbol": sym,
                        "title": f"{sym} · {tag}",
                        "summary": f"收盘价 {stats['price']}，体制：{stats['regime']['label_zh']}，量比 {stats['volume_ratio']}x。",
                        "target_workspace": f"/stock/{sym}?rightTab=strategy",
                        "read": False,
                        "as_of_date": as_of_d,
                    }
                )
            elif stats["rsi14"] is not None and (stats["rsi14"] <= 30.0 or stats["rsi14"] >= 75.0):
                state_zh = "超卖区" if stats["rsi14"] <= 30.0 else "超买区"
                bar_deltas.append(
                    {
                        "id": f"delta:rsi_extreme:{sym}:{as_of_d}",
                        "priority": "P1",
                        "category": "MOMENTUM_EXTREME",
                        "symbol": sym,
                        "title": f"{sym} Wilder RSI14 进入{state_zh} ({stats['rsi14']:.1f})",
                        "summary": f"基于已收盘日线计算，当前体制：{stats['regime']['label_zh']}。",
                        "target_workspace": f"/stock/{sym}",
                        "read": False,
                        "as_of_date": as_of_d,
                    }
                )

        db_deltas = self._collect_db_deltas(tables, latest_prices)
        all_deltas = db_deltas + bar_deltas
        all_deltas.sort(key=lambda item: (_PRIORITY_ORDER.get(str(item.get("priority")), 9), str(item.get("id"))))

        return {
            "as_of_utc": _utc_iso_now(),
            "offline_ready": True,
            "market_regime": market_regime,
            "macro_pulse": macro_pulse,
            "deltas": all_deltas[:30],
            "ledger_summary": self._build_ledger_summary(tables),
            "strategy_health": self._build_strategy_health(tables),
        }
