"""A09 signal hub, emission and opportunity discovery."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd
from fastapi import HTTPException, Query
from sqlalchemy import inspect as sa_inspect, text as sa_text

import database
from quant_core import indicators as qind
from quant_core.markets import normalize_interval_token, normalize_market_code, to_contract_interval
from quant_engine.a09_signal_hub import A09PermissionError, A09SignalHub, evaluate_near_proximity
from schemas.v2_quant import V2A09SignalEmitRequest
from strategy_spec.schema_v2 import RiskConfig

from .canonical import CANONICAL_STRATEGIES
from .evidence import _safe_float
from .market_data import _load_closed_bars_for_symbol, get_market_store
from .models import MIN_SAMPLE_FOR_RATE


def _get_a09_signal_hub() -> A09SignalHub:
    """Resolve A09SignalHub against the active `database.engine` (test-isolation friendly)."""
    return A09SignalHub(engine=database.engine)


def emit_v2_a09_signal(req: V2A09SignalEmitRequest) -> Dict[str, Any]:
    """Emit an A09 idempotent signal event with deterministic proximity evaluation & lifecycle authority gates."""
    proximity: Optional[Dict[str, Any]] = None
    has_proximity_inputs = (
        req.value is not None or req.threshold is not None or req.atr is not None
    )
    try:
        if has_proximity_inputs:
            proximity = evaluate_near_proximity(
                req.value,
                req.threshold,
                req.atr,
                direction=req.direction,
                near_atr_band=req.near_atr_band,
                hard_gates_passed=req.hard_gates_passed,
            )

        if req.opportunity_status is not None and req.opportunity_status.strip():
            opp_status = req.opportunity_status.strip().upper()
        elif proximity is not None:
            opp_status = (
                proximity["state"]
                if proximity["state"] in ("TRIGGERED", "NEAR", "WATCH")
                else "WATCH"
            )
        else:
            opp_status = "TRIGGERED"

        result = _get_a09_signal_hub().emit_signal(
            consumer_id=req.consumer_id,
            strategy_id=req.strategy_id,
            snapshot_id=req.snapshot_id,
            symbol=req.symbol,
            timeframe=req.timeframe,
            bar_close_utc=req.bar_close_utc,
            transition_type=req.transition_type,
            channel=req.channel,
            lifecycle_stage=req.lifecycle_stage,
            opportunity_status=opp_status,
            proximity=proximity,
            payload=req.payload,
        )
        return {"schema_version": "quantpilot.a09_signal_event/v2", **result}
    except A09PermissionError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.error_code, "message": exc.message, **exc.context},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_A09_SIGNAL_REQUEST", "message": str(exc)},
        ) from exc


_CORE_A09_SCAN_PRIORITY: Tuple[str, ...] = (
    "NVDA",
    "AAPL",
    "MSFT",
    "SPY",
    "QQQ",
    "AVGO",
    "META",
    "AMZN",
    "GOOGL",
    "TSLA",
    "AMD",
    "0700.HK",
    "BTC-USDT",
)

_A09_STAGE_ORDER: Dict[str, int] = {
    "TRIGGERED": 0,
    "NEAR": 1,
    "PLAN": 2,
    "WATCH": 3,
    "EXECUTED": 4,
    "EXPIRED": 5,
}

_VALID_A09_STAGES: frozenset[str] = frozenset(_A09_STAGE_ORDER.keys())


def _format_proximity_label_zh(
    *,
    stage: str,
    prox_state: str,
    atr_distance: Optional[float],
    action_noun: str = "突破",
) -> str:
    if stage == "EXPIRED":
        return "已过期"
    if stage == "EXECUTED":
        return "已模拟执行"
    if stage == "PLAN":
        return "已转入计划"
    if prox_state == "TRIGGERED" or stage == "TRIGGERED":
        return "已满足触发条件"
    if atr_distance is not None and math.isfinite(float(atr_distance)):
        if prox_state == "NEAR" or stage == "NEAR":
            return f"{float(atr_distance):.2f}× ATR 距{action_noun}"
        return f"{float(atr_distance):.2f}× ATR 观察中"
    return "预热/待计算"


def _compute_dual_track_scorecard_summary() -> Dict[str, Any]:
    """Read honest Dual-Track Scorecard metrics (`v2_multi_h` vs read-only `v1_legacy_12bar`).

    Strictly enforces `win_rate_pct = None` whenever `sample_count < MIN_SAMPLE_FOR_RATE` (10).
    """
    eng = database.engine
    v2_samples = 0
    v2_wins = 0
    v2_rets: List[float] = []

    v1_samples = 0
    v1_wins = 0
    v1_rets: List[float] = []

    try:
        insp = sa_inspect(eng)
        tables = set(insp.get_table_names())

        # 1. v2_multi_h track: strictly matured forward shadow trades (NEVER BACKFILL)
        if "shadow_trades" in tables:
            with eng.connect() as conn:
                rows = conn.execute(
                    sa_text(
                        """
                        SELECT net_pnl, return_pct
                        FROM shadow_trades
                        WHERE UPPER(COALESCE(status, '')) IN ('CLOSED', 'EXITED')
                          AND UPPER(COALESCE(source_mode, 'FORWARD')) = 'FORWARD'
                          AND COALESCE(is_attributed, 1) = 1
                        """
                    )
                ).fetchall()
            for r in rows:
                pnl = r[0]
                ret = r[1]
                if pnl is None and ret is None:
                    continue
                v2_samples += 1
                val = float(ret) if ret is not None else float(pnl)
                if val > 0.0:
                    v2_wins += 1
                if ret is not None and math.isfinite(float(ret)):
                    v2_rets.append(float(ret))

        # 2. v1_legacy_12bar track (strictly read-only historical archive)
        if "direction_scorecard_entries" in tables:
            with eng.connect() as conn:
                rows = conn.execute(
                    sa_text(
                        """
                        SELECT hit, signed_return_pct
                        FROM direction_scorecard_entries
                        WHERE UPPER(COALESCE(eval_status, '')) = 'MATURED'
                          AND UPPER(COALESCE(direction, '')) IN ('UP', 'DOWN')
                        """
                    )
                ).fetchall()
            for r in rows:
                hit_val = r[0]
                sret = r[1]
                v1_samples += 1
                if bool(hit_val):
                    v1_wins += 1
                if sret is not None and math.isfinite(float(sret)):
                    v1_rets.append(float(sret))
    except Exception:
        pass

    v2_sufficient = v2_samples >= MIN_SAMPLE_FOR_RATE
    v2_win_rate = round((v2_wins / v2_samples) * 100.0, 2) if v2_sufficient else None
    v2_avg_ret = round(float(np.mean(v2_rets)), 3) if v2_rets else None

    v1_sufficient = v1_samples >= MIN_SAMPLE_FOR_RATE
    v1_win_rate = round((v1_wins / v1_samples) * 100.0, 2) if v1_sufficient else None
    v1_avg_ret = round(float(np.mean(v1_rets)), 3) if v1_rets else None

    return {
        "min_sample_threshold": MIN_SAMPLE_FOR_RATE,
        "v2_multi_h": {
            "track_id": "v2_multi_h",
            "label_zh": "v2 多周期因果 (1d / 3d / 5d)",
            "read_only": False,
            "sample_count": v2_samples,
            "sample_sufficient": v2_sufficient,
            "min_sample_threshold": MIN_SAMPLE_FOR_RATE,
            "win_rate_pct": v2_win_rate,
            "avg_net_return_pct": v2_avg_ret,
            "disclosure_zh": (
                "仅统计严格归因的前向模拟已平仓样本（严禁回填数据混入）；样本 < 10 笔强制隐藏胜率。"
            ),
            "horizons": [
                {
                    "horizon_label": h_lbl,
                    "sample_count": v2_samples if h_lbl == "5d" else 0,
                    "sample_sufficient": v2_sufficient if h_lbl == "5d" else False,
                    "win_rate_pct": v2_win_rate if h_lbl == "5d" else None,
                    "avg_net_return_pct": v2_avg_ret if h_lbl == "5d" else None,
                }
                for h_lbl in ("1d", "3d", "5d")
            ],
        },
        "v1_legacy_12bar": {
            "track_id": "v1_legacy_12bar",
            "label_zh": "v1 历史归档 12-Bar（只读）",
            "read_only": True,
            "sample_count": v1_samples,
            "sample_sufficient": v1_sufficient,
            "min_sample_threshold": MIN_SAMPLE_FOR_RATE,
            "win_rate_pct": v1_win_rate,
            "avg_net_return_pct": v1_avg_ret,
            "disclosure_zh": (
                "1.x 12-Bar 方向记分卡历史只读归档，不与 2.0 轨道混算；成熟方向样本 < 10 笔隐藏胜率。"
            ),
            "horizons": [
                {
                    "horizon_label": "12-bar",
                    "sample_count": v1_samples,
                    "sample_sufficient": v1_sufficient,
                    "win_rate_pct": v1_win_rate,
                    "avg_net_return_pct": v1_avg_ret,
                }
            ],
        },
    }


def _discover_core_a09_symbols(explicit_symbols: Optional[str], max_symbols: int = 16) -> List[str]:
    if explicit_symbols and explicit_symbols.strip():
        parsed = [s.strip().upper() for s in explicit_symbols.split(",") if s.strip()]
        return list(dict.fromkeys(parsed))[:max_symbols]

    cached: List[str] = []
    try:
        inv = get_market_store().get_storage_inventory()
        for g in inv.get("groups") or []:
            for sym in g.get("symbols") or []:
                s = str(sym or "").strip().upper()
                if s:
                    cached.append(s)
    except Exception:
        cached = []

    unique_cached = list(dict.fromkeys(cached))
    priority_hits = [s for s in _CORE_A09_SCAN_PRIORITY if s in unique_cached]
    remaining = sorted(s for s in unique_cached if s not in priority_hits)
    return (priority_hits + remaining)[:max_symbols]


def list_v2_a09_opportunities(
    stage: Optional[str] = Query(
        default=None,
        description="Optional stage filter: TRIGGERED | NEAR | WATCH | PLAN | EXECUTED | EXPIRED",
    ),
    timeframe: str = Query(default="1d", description="Target causal bar timeframe (default 1d)"),
    symbols: Optional[str] = Query(default=None, description="Optional comma-separated symbols to scan"),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    """Return A09 Opportunity Center signals with deterministic ATR proximity, Entry/SL/TP plans & Dual-Track Scorecard."""
    stage_filter: Optional[str] = None
    if stage is not None and stage.strip():
        st_up = stage.strip().upper()
        if st_up != "ALL":
            if st_up not in _VALID_A09_STAGES:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "INVALID_A09_STAGE",
                        "message": f"Unsupported stage {stage!r}; allowed: {sorted(_VALID_A09_STAGES)}",
                    },
                )
            stage_filter = st_up

    norm_tf = to_contract_interval(normalize_interval_token(timeframe))
    all_items: List[Dict[str, Any]] = []
    seen_pairs: set[Tuple[str, str]] = set()

    # 1. Include persisted A09 Unified Signal Hub events (TRIGGERED / NEAR / WATCH / PLAN / EXECUTED / EXPIRED)
    try:
        persisted_events = _get_a09_signal_hub().list_signal_events()
    except Exception:
        persisted_events = []

    for ev in reversed(persisted_events):
        ev_stage = str(ev.get("opportunity_status") or "WATCH").strip().upper()
        if ev_stage not in _VALID_A09_STAGES:
            ev_stage = "WATCH"
        sym = str(ev.get("symbol") or "").strip().upper()
        strat_id = str(ev.get("strategy_id") or "").strip()
        if not sym or not strat_id:
            continue
        payload = ev.get("payload") if isinstance(ev.get("payload"), Mapping) else {}
        strat_cfg = CANONICAL_STRATEGIES.get(strat_id)
        strat_title = strat_cfg["spec"].title if strat_cfg else strat_id

        entry_px = _safe_float(payload.get("entry_price"), 4)
        sl_px = _safe_float(payload.get("stop_loss_price"), 4)
        tp_px = _safe_float(payload.get("take_profit_price"), 4)
        rr: Optional[float] = None
        if entry_px is not None and sl_px is not None and tp_px is not None:
            risk_d = abs(entry_px - sl_px)
            if risk_d > 1e-6:
                rr = round(abs(tp_px - entry_px) / risk_d, 2)

        atr_dist = _safe_float(ev.get("atr_distance"), 4)
        prox_state = str(ev.get("proximity_state") or ev_stage)
        all_items.append(
            {
                "opportunity_id": str(ev["event_id"]),
                "source": "A09_EVENT",
                "symbol": sym,
                "market": normalize_market_code(sym),
                "strategy_id": strat_id,
                "strategy_title": strat_title,
                "timeframe": str(ev.get("timeframe") or norm_tf),
                "stage": ev_stage,
                "channel": str(ev.get("channel") or "RESEARCH_OBSERVE"),
                "lifecycle_stage": str(ev.get("lifecycle_stage") or "RESEARCH_DRAFT"),
                "bar_close_utc": str(ev.get("bar_close_utc") or ""),
                "close_price": _safe_float(payload.get("close_price"), 4) or entry_px,
                "atr_14": _safe_float(payload.get("atr_14"), 4),
                "threshold_price": _safe_float(payload.get("threshold_price"), 4),
                "proximity_state": prox_state,
                "atr_distance": atr_dist,
                "signed_gap": _safe_float(ev.get("signed_gap"), 4),
                "unit_basis": str(ev.get("unit_basis") or "ATR_14"),
                "proximity_label_zh": _format_proximity_label_zh(
                    stage=ev_stage,
                    prox_state=prox_state,
                    atr_distance=atr_dist,
                ),
                "rule_summary_zh": str(
                    payload.get("rule_summary_zh")
                    or f"A09 事件 ({ev.get('transition_type')}) · 通道 {ev.get('channel')}"
                ),
                "entry_price": entry_px,
                "stop_loss_price": sl_px,
                "take_profit_price": tp_px,
                "risk_reward_ratio": rr,
                "expiry_reason": ev.get("expiry_reason"),
            }
        )
        seen_pairs.add((sym, strat_id))

    # 2. Causally scan core cached local Parquet symbols with single-source quant_core.indicators + evaluate_near_proximity
    scan_symbols = _discover_core_a09_symbols(symbols)
    scanned_ok: List[str] = []

    for sym in scan_symbols:
        try:
            loaded = _load_closed_bars_for_symbol(sym, interval=norm_tf, adjustment="raw", include_user_imported=True)
        except Exception:
            continue
        if loaded is None:
            continue
        df, dates, closed_bars, used_tf = loaded
        if len(df) < 30:
            continue
        scanned_ok.append(sym)

        closes = pd.to_numeric(df["close"], errors="coerce").astype(float)
        ema_12 = qind.ema(closes, length=12)
        ema_20 = qind.ema(closes, length=20)
        ema_34 = qind.ema(closes, length=34)
        ema_50 = qind.ema(closes, length=50)
        sma_50 = qind.sma(closes, length=50)
        adx_14 = qind.adx(df, length=14)["adx"]
        rsi_14 = qind.rsi(closes, length=14)
        atr_14 = qind.atr(df, length=14)
        donch_15 = qind.donchian_channel(df, length=15)["upper"]

        last_idx = len(df) - 1
        close_px = _safe_float(closes.iloc[last_idx], 4)
        atr_val = _safe_float(atr_14.iloc[last_idx], 4)
        if close_px is None or close_px <= 0.0:
            continue

        last_bar = closed_bars[-1]
        bar_close_utc = str(
            last_bar.get("available_at_utc")
            or last_bar.get("bar_end_utc")
            or f"{dates[-1]}T21:00:00Z"
        )

        # Evaluate 3 distinct v2 rule families causally via evaluate_near_proximity
        e12 = _safe_float(ema_12.iloc[last_idx], 4)
        e20 = _safe_float(ema_20.iloc[last_idx], 4)
        e34 = _safe_float(ema_34.iloc[last_idx], 4)
        e50 = _safe_float(ema_50.iloc[last_idx], 4)
        s50 = _safe_float(sma_50.iloc[last_idx], 4)
        adx_v = _safe_float(adx_14.iloc[last_idx], 2)
        rsi_v = _safe_float(rsi_14.iloc[last_idx], 2)
        donch_u = _safe_float(donch_15.iloc[last_idx], 4)

        candidates: List[Tuple[str, Optional[float], str, bool, str, str]] = []
        if e12 is not None and e34 is not None:
            a1_thr = max(e12, e34)
            a1_gate = bool((adx_v is not None and adx_v >= 20.0) and (e12 > e34))
            candidates.append(
                (
                    "A1_TSMOM_EMA_ADX",
                    a1_thr,
                    "above",
                    a1_gate,
                    f"EMA12({e12:.2f}) / EMA34({e34:.2f}) · Wilder ADX={adx_v if adx_v is not None else '—'}",
                    "突破",
                )
            )
        if donch_u is not None:
            d1_gate = bool(e50 is not None and close_px >= e50)
            candidates.append(
                (
                    "D1_TTM_SQUEEZE_ORB",
                    donch_u,
                    "above",
                    d1_gate,
                    f"15日唐奇安上沿 {donch_u:.2f} · 趋势门禁 Close≥EMA50",
                    "突破",
                )
            )
        if e20 is not None and atr_val is not None and atr_val > 0.0 and rsi_v is not None:
            c1_thr = close_px if rsi_v <= 36.0 else round(max(0.01, e20 - 1.0 * atr_val), 4)
            c1_gate = bool(s50 is not None and close_px > s50)
            candidates.append(
                (
                    "C1_RSI_ZSCORE_MR",
                    c1_thr,
                    "below",
                    c1_gate,
                    f"Wilder RSI(14)={rsi_v:.1f} · 回归锚点 {c1_thr:.2f} (SMA50 顺大势)",
                    "超卖触发",
                )
            )

        best_for_sym: Optional[Dict[str, Any]] = None
        best_rank: Tuple[int, float] = (99, 1e9)

        for strat_id, thr_px, direction, gate_ok, summary_zh, action_noun in candidates:
            if (sym, strat_id) in seen_pairs:
                continue
            prox = evaluate_near_proximity(
                close_px,
                thr_px,
                atr_val,
                direction=direction,
                near_atr_band=0.5,
                hard_gates_passed=gate_ok,
            )
            p_state = str(prox["state"])
            stage_val = p_state if p_state in ("TRIGGERED", "NEAR", "WATCH") else "WATCH"
            atr_dist = _safe_float(prox.get("atr_distance"), 4)
            signed_gap = _safe_float(prox.get("signed_gap"), 4)

            risk_cfg: RiskConfig = CANONICAL_STRATEGIES[strat_id]["spec"].risk
            eff_atr = atr_val if (atr_val is not None and atr_val > 0.0) else close_px * 0.02
            if stage_val == "NEAR" and direction == "above" and thr_px is not None:
                entry_px = round(max(close_px, thr_px), 4)
            else:
                entry_px = round(close_px, 4)
            stop_dist = max(float(risk_cfg.stop_loss_atr_mult) * eff_atr, entry_px * 0.005)
            sl_px = round(max(0.01, entry_px - stop_dist), 4)
            tp_px = round(entry_px + float(risk_cfg.take_profit_r_mult) * stop_dist, 4)
            rr = round((tp_px - entry_px) / max(1e-6, entry_px - sl_px), 2)

            cand_item = {
                "opportunity_id": f"scan:{sym}:{strat_id}:{used_tf}",
                "source": "LIVE_CAUSAL_SCAN",
                "symbol": sym,
                "market": normalize_market_code(sym),
                "strategy_id": strat_id,
                "strategy_title": CANONICAL_STRATEGIES[strat_id]["spec"].title,
                "timeframe": used_tf,
                "stage": stage_val,
                "channel": "RESEARCH_OBSERVE",
                "lifecycle_stage": "RESEARCH_BACKTEST",
                "bar_close_utc": bar_close_utc,
                "close_price": close_px,
                "atr_14": atr_val,
                "threshold_price": thr_px,
                "proximity_state": p_state,
                "atr_distance": atr_dist,
                "signed_gap": signed_gap,
                "unit_basis": str(prox.get("unit_basis") or "ATR_14"),
                "proximity_label_zh": _format_proximity_label_zh(
                    stage=stage_val,
                    prox_state=p_state,
                    atr_distance=atr_dist,
                    action_noun=action_noun,
                ),
                "rule_summary_zh": summary_zh,
                "entry_price": entry_px,
                "stop_loss_price": sl_px,
                "take_profit_price": tp_px,
                "risk_reward_ratio": rr,
                "expiry_reason": None,
            }
            rank = (
                _A09_STAGE_ORDER.get(stage_val, 9),
                float(atr_dist) if atr_dist is not None else 1e6,
            )
            if stage_val in ("TRIGGERED", "NEAR"):
                all_items.append(cand_item)
                seen_pairs.add((sym, strat_id))
            if rank < best_rank:
                best_rank = rank
                best_for_sym = cand_item

        # Ensure every scanned symbol has at least its closest WATCH candidate if neither TRIGGERED nor NEAR hit.
        if best_for_sym is not None and (sym, best_for_sym["strategy_id"]) not in seen_pairs:
            all_items.append(best_for_sym)
            seen_pairs.add((sym, best_for_sym["strategy_id"]))

    all_items.sort(
        key=lambda it: (
            _A09_STAGE_ORDER.get(str(it["stage"]), 9),
            float(it["atr_distance"]) if it.get("atr_distance") is not None else 1e6,
            str(it["symbol"]),
            str(it["strategy_id"]),
        )
    )

    stage_counts: Dict[str, int] = {k: 0 for k in _A09_STAGE_ORDER}
    for it in all_items:
        st = str(it["stage"])
        if st in stage_counts:
            stage_counts[st] += 1

    filtered = [it for it in all_items if stage_filter is None or it["stage"] == stage_filter][:limit]
    scorecard = _compute_dual_track_scorecard_summary()

    return {
        "schema_version": "quantpilot.a09_opportunities/v2",
        "as_of_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "timeframe": norm_tf,
        "total_count": len(filtered),
        "stage_counts": stage_counts,
        "scanned_symbols": scanned_ok,
        "opportunities": filtered,
        "scorecard": scorecard,
    }
