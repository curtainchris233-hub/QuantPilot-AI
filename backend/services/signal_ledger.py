"""Zero-Lookahead Signal Verification & Brier Calibration Ledger Service.

Records every triggered Price/SMA/Chanlun Trend/Desk signal idempotently and backfills
settled forward returns (EOD, T+3, T+5), MAE/MFE, and T1-before-stop outcomes strictly
after trading sessions close:
- Strict zero-lookahead: never fills T+3 or T+5 until 3 / 5 settled trading days have elapsed
  strictly after `trigger_date`; never resolves `t1_stop_outcome` on same-day or unclosed bars.
- Conservative dual-touch rule: if both `stop_loss_price` and `target_1_price` trade within
  the same daily bar after `trigger_date`, intrabar sequence is unknown so it counts as `LOSS`.
- Strictly separates LONG win rate from BEAR_DEFENSE interception effectiveness — NEVER mixes
  both into one headline number.
- Computes Brier probability calibration score (`mean((p_pred - y)^2)`), 4-bin reliability
  table, and downward-only probability correction once `resolved_count >= min_resolved` (20).
"""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from database import Base, SessionLocal, _migrate_columns, _schema_lock, engine
from models.signal_ledger import SignalLedgerEntry
from services.sample_policy import (
    MIN_WIN_RATE_SAMPLES,
    rate_pct_if_sufficient,
    sample_is_sufficient,
)

logger = logging.getLogger(__name__)

DEFAULT_MIN_RESOLVED_FOR_CALIBRATION = 20

CALIBRATION_BINS: Tuple[Tuple[float, float, str], ...] = (
    (0.0, 0.4, "0.00 - 0.40"),
    (0.4, 0.5, "0.40 - 0.50"),
    (0.5, 0.6, "0.50 - 0.60"),
    (0.6, 1.01, "0.60 - 1.00"),
)

SIGNAL_TYPE_LABELS_ZH: Dict[str, str] = {
    "PRICE_ABOVE": "价格上破预警",
    "PRICE_BELOW": "价格下破预警",
    "SMA_ABOVE": "均线向上突破",
    "SMA_BELOW": "均线向下跌破",
    "NEW_BUY_POINT": "缠论新买点",
    "NEW_SELL_POINT": "缠论新卖点",
    "ZHONGSHU_BREAKOUT": "中枢上沿突破",
    "ZHONGSHU_BREAKDOWN": "中枢下沿跌破",
    "RESONANCE_FLIP": "多周期共振切换",
    "PENDING_TRIGGER_NEAR": "临近结构触发",
    "VETO_BLOCK": "风控黑天鹅拦截",
    "DESK_GO": "交易台法则放行",
    "DESK_GO_SMALLER": "交易台法则缩仓放行",
    "PINE_ENTRY_BREAKOUT": "Pine 入场触发",
    "PINE_STOP_TRIGGER": "Pine 止损防守触发",
    "PINE_T1_HIT": "Pine 第一目标触及",
    "TV_WEBHOOK_SIGNAL": "TradingView 外部告警",
}

_ledger_ready_engine_id: Optional[int] = None


def ensure_signal_ledger_tables() -> None:
    global _ledger_ready_engine_id
    if _ledger_ready_engine_id == id(engine):
        return
    with _schema_lock:
        Base.metadata.create_all(bind=engine, tables=[SignalLedgerEntry.__table__])
        _migrate_columns(engine)
        _ledger_ready_engine_id = id(engine)


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _normalize_probability(val: Any) -> Optional[float]:
    f = _safe_float(val)
    if f is None:
        return None
    if 0.0 < f < 1.0:
        return round(f, 4)
    if 1.0 < f < 100.0:
        return round(f / 100.0, 4)
    return None


def resolve_t1_before_stop(
    *,
    direction: str,
    entry_price: Optional[float],
    stop_loss_price: Optional[float],
    target_1_price: Optional[float],
    after_bars: Sequence[Dict[str, Any]],
) -> Tuple[str, Optional[str]]:
    """Resolve Target-1 vs Stop-Loss strictly on settled bars AFTER `trigger_date`.

    Conservative reading: if both `stop_loss_price` and `target_1_price` are touched inside
    the same daily bar, intrabar ordering cannot be proven from daily OHLC so it resolves
    as `"LOSS"`.
    """
    sl = _safe_float(stop_loss_price)
    t1 = _safe_float(target_1_price)
    entry = _safe_float(entry_price)
    if sl is None or t1 is None or sl <= 0 or t1 <= 0:
        return "UNCONFIGURED", None

    norm_dir = str(direction or "LONG").strip().upper()
    is_short = norm_dir in ("SHORT", "SELL", "BEAR_DEFENSE") and t1 < sl
    if entry is not None and entry > 0:
        if not is_short and not (sl < entry < t1):
            return "UNCONFIGURED", None
        if is_short and not (t1 < entry < sl):
            return "UNCONFIGURED", None

    for b in after_bars:
        d_str = str(b.get("date") or "")[:10]
        if not d_str:
            continue
        hi = _safe_float(b.get("high")) or _safe_float(b.get("close"))
        lo = _safe_float(b.get("low")) or _safe_float(b.get("close"))
        if hi is None or lo is None or hi <= 0 or lo <= 0:
            continue
        if is_short:
            stop_hit = hi >= sl
            t1_hit = lo <= t1
        else:
            stop_hit = lo <= sl
            t1_hit = hi >= t1

        # Stop checked FIRST -> dual touch in one bar conservatively counts as LOSS.
        if stop_hit:
            return "LOSS", d_str
        if t1_hit:
            return "WIN", d_str

    return "OPEN", None


def evaluate_signal_hit(
    direction: str,
    ret_eod_pct: Optional[float],
    ret_t3_pct: Optional[float],
    ret_t5_pct: Optional[float],
    mae_pct: Optional[float],
) -> Tuple[bool, Optional[bool], Optional[float], Optional[str]]:
    """Evaluate settled outcome strictly separating LONG vs BEAR_DEFENSE.

    Returns `(settled, hit, primary_ret_pct, ret_source)`.
    """
    norm_dir = str(direction or "LONG").strip().upper()
    primary_ret: Optional[float] = None
    ret_source: Optional[str] = None
    for k, v in (("ret_t3_pct", ret_t3_pct), ("ret_eod_pct", ret_eod_pct), ("ret_t5_pct", ret_t5_pct)):
        fv = _safe_float(v)
        if fv is not None:
            primary_ret = fv
            ret_source = k
            break

    mae = _safe_float(mae_pct)
    if norm_dir == "BEAR_DEFENSE":
        settled = (primary_ret is not None) or (mae is not None)
        if not settled:
            return False, None, None, None
        hit = bool((primary_ret is not None and primary_ret < 0.0) or (mae is not None and mae <= -1.0))
        return True, hit, primary_ret, ret_source

    settled = primary_ret is not None
    hit = bool(primary_ret > 0.0) if settled and primary_ret is not None else None
    return settled, hit, primary_ret, ret_source


def _serialize_entry(row: SignalLedgerEntry) -> Dict[str, Any]:
    settled, hit, primary_ret, ret_source = evaluate_signal_hit(
        row.direction,
        row.ret_eod_pct,
        row.ret_t3_pct,
        row.ret_t5_pct,
        row.mae_pct,
    )
    return {
        "id": row.id,
        "dedupe_key": row.dedupe_key,
        "source": row.source,
        "signal_type": row.signal_type,
        "signal_label_zh": SIGNAL_TYPE_LABELS_ZH.get(row.signal_type, row.signal_type),
        "direction": row.direction,
        "symbol": row.symbol,
        "market": row.market,
        "title": row.title,
        "trigger_date": row.trigger_date,
        "triggered_at": row.triggered_at.replace(tzinfo=timezone.utc).isoformat() if row.triggered_at else None,
        "entry_price": row.entry_price,
        "reference_level": row.reference_level,
        "p_pred": getattr(row, "p_pred", None),
        "stop_loss_price": getattr(row, "stop_loss_price", None),
        "target_1_price": getattr(row, "target_1_price", None),
        "t1_stop_outcome": getattr(row, "t1_stop_outcome", None),
        "t1_stop_resolved_date": getattr(row, "t1_stop_resolved_date", None),
        "signal_tier": getattr(row, "signal_tier", None) or "RESEARCH_CANDIDATE",
        "strategy_id": getattr(row, "strategy_id", None),
        "strategy_version_tag": getattr(row, "strategy_version_tag", None),
        "expected_return_pct": getattr(row, "expected_return_pct", None),
        "is_simulation": bool(getattr(row, "is_simulation", False)),
        "status": row.status,
        "settled": settled,
        "outcome_hit": hit if settled else row.outcome_hit,
        "primary_ret_pct": primary_ret,
        "ret_source": ret_source,
        "ret_eod_pct": row.ret_eod_pct,
        "ret_t3_pct": row.ret_t3_pct,
        "ret_t5_pct": row.ret_t5_pct,
        "mae_pct": row.mae_pct,
        "mfe_pct": row.mfe_pct,
        "backfilled_at": row.backfilled_at.replace(tzinfo=timezone.utc).isoformat() if row.backfilled_at else None,
    }


def record_signal_event(
    *,
    dedupe_key: str,
    source: str,
    signal_type: str,
    direction: str,
    symbol: str,
    market: str = "us_equity",
    title: str,
    entry_price: float,
    reference_level: Optional[float] = None,
    p_pred: Optional[float] = None,
    stop_loss_price: Optional[float] = None,
    target_1_price: Optional[float] = None,
    triggered_at: Optional[datetime] = None,
    signal_tier: str = "RESEARCH_CANDIDATE",
    strategy_id: Optional[str] = None,
    strategy_version_tag: Optional[str] = None,
    expected_return_pct: Optional[float] = None,
    is_simulation: bool = False,
) -> Optional[Dict[str, Any]]:
    """Idempotently record a triggered alert, trend setup, verified strategy signal, or desk call into the ledger."""
    price = _safe_float(entry_price)
    if price is None or price <= 0 or not dedupe_key.strip():
        return None
    ensure_signal_ledger_tables()

    ts = triggered_at or datetime.now(timezone.utc)
    if ts.tzinfo is not None:
        ts_naive = ts.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        ts_naive = ts
    trigger_date = ts_naive.strftime("%Y-%m-%d")
    norm_dir = "BEAR_DEFENSE" if str(direction or "").strip().upper() == "BEAR_DEFENSE" else "LONG"

    norm_p = _normalize_probability(p_pred)
    sl_val = _safe_float(stop_loss_price)
    t1_val = _safe_float(target_1_price)
    has_valid_bracket = False
    if sl_val is not None and t1_val is not None and sl_val > 0 and t1_val > 0:
        if norm_dir == "LONG" and sl_val < price < t1_val:
            has_valid_bracket = True
        elif norm_dir == "BEAR_DEFENSE" and t1_val < price < sl_val:
            has_valid_bracket = True

    tier_clean = str(signal_tier or "RESEARCH_CANDIDATE").strip().upper()
    if tier_clean not in ("FORMAL", "RESEARCH_CANDIDATE", "PROTECTIVE_RISK"):
        tier_clean = "RESEARCH_CANDIDATE"

    db = SessionLocal()
    try:
        existing = db.query(SignalLedgerEntry).filter_by(dedupe_key=dedupe_key.strip()).first()
        if existing is not None:
            return _serialize_entry(existing)

        row = SignalLedgerEntry(
            dedupe_key=dedupe_key.strip()[:128],
            source=str(source or "PRICE_ALERT").strip().upper()[:24],
            signal_type=str(signal_type or "SIGNAL").strip().upper()[:40],
            direction=norm_dir,
            symbol=str(symbol or "").strip().upper()[:32],
            market=str(market or "us_equity").strip()[:24],
            title=str(title or "")[:180],
            trigger_date=trigger_date,
            triggered_at=ts_naive,
            entry_price=round(price, 4),
            reference_level=round(float(reference_level), 4) if _safe_float(reference_level) is not None else None,
            p_pred=norm_p,
            stop_loss_price=round(sl_val, 4) if has_valid_bracket and sl_val is not None else None,
            target_1_price=round(t1_val, 4) if has_valid_bracket and t1_val is not None else None,
            t1_stop_outcome="OPEN" if has_valid_bracket else None,
            signal_tier=tier_clean,
            strategy_id=str(strategy_id).strip()[:64] if strategy_id else None,
            strategy_version_tag=str(strategy_version_tag).strip()[:128] if strategy_version_tag else None,
            expected_return_pct=round(float(expected_return_pct), 2) if _safe_float(expected_return_pct) is not None else None,
            is_simulation=bool(is_simulation),
            status="OPEN",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_entry(row)
    except Exception as exc:
        db.rollback()
        logger.debug("Signal ledger record skipped for %s: %s", dedupe_key, exc)
        return None
    finally:
        db.close()


def backfill_open_signals(
    *,
    as_of_date: Optional[date] = None,
    bars_fetcher: Optional[Callable[[str], Sequence[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Strictly zero-lookahead backfill of EOD, T+3, T+5 returns, MAE/MFE, and T1-before-stop outcomes.

    Only daily bars with `bar["date"] <= max_settled_date` are ever consulted.
    When `as_of_date` is omitted, `max_settled_date` defaults to UTC yesterday so an unfinished
    in-progress bar is never treated as a final close.
    """
    ensure_signal_ledger_tables()
    now_utc = datetime.now(timezone.utc)
    max_settled_d = as_of_date if as_of_date is not None else (now_utc.date() - timedelta(days=1))
    max_settled_str = max_settled_d.isoformat()

    if bars_fetcher is None:
        from data_gateway.gateway import gateway

        def _default_fetch(sym: str) -> Sequence[Dict[str, Any]]:
            return gateway.get_historical_bars(sym, period="3mo", interval="1d", force_refresh=False)

        fetch_fn = _default_fetch
    else:
        fetch_fn = bars_fetcher

    db = SessionLocal()
    checked = 0
    updated = 0
    completed = 0
    t1_resolved = 0
    bars_cache: Dict[str, List[Dict[str, Any]]] = {}

    try:
        rows = (
            db.query(SignalLedgerEntry)
            .filter(
                (SignalLedgerEntry.status.in_(["OPEN", "PARTIAL"]))
                | (SignalLedgerEntry.t1_stop_outcome == "OPEN")
            )
            .order_by(SignalLedgerEntry.triggered_at.asc())
            .all()
        )
        for row in rows:
            checked += 1
            sym = row.symbol
            if sym not in bars_cache:
                try:
                    raw_bars = list(fetch_fn(sym) or [])
                    cleaned = [
                        b
                        for b in raw_bars
                        if str(b.get("date") or "")[:10]
                        and (_safe_float(b.get("close")) or 0.0) > 0
                    ]
                    cleaned.sort(key=lambda b: str(b["date"])[:10])
                    bars_cache[sym] = cleaned
                except Exception as exc:
                    logger.debug("Backfill bars fetch failed for %s: %s", sym, exc)
                    bars_cache[sym] = []

            settled_bars = [
                b for b in bars_cache[sym] if str(b["date"])[:10] <= max_settled_str
            ]
            if not settled_bars:
                continue

            entry_px = float(row.entry_price)
            if entry_px <= 0:
                continue

            trig_d = str(row.trigger_date)[:10]
            same_day = [b for b in settled_bars if str(b["date"])[:10] == trig_d]
            after_days = [b for b in settled_bars if str(b["date"])[:10] > trig_d]

            changed = False
            if row.status in ("OPEN", "PARTIAL"):
                if same_day and row.ret_eod_pct is None:
                    c0 = float(same_day[-1]["close"])
                    row.ret_eod_pct = round(((c0 - entry_px) / entry_px) * 100.0, 2)
                    changed = True

                if len(after_days) >= 3 and row.ret_t3_pct is None:
                    c3 = float(after_days[2]["close"])
                    row.ret_t3_pct = round(((c3 - entry_px) / entry_px) * 100.0, 2)
                    changed = True

                if len(after_days) >= 5 and row.ret_t5_pct is None:
                    c5 = float(after_days[4]["close"])
                    row.ret_t5_pct = round(((c5 - entry_px) / entry_px) * 100.0, 2)
                    changed = True

                # Window bars up to T+5 for MAE / MFE calculation
                window_bars = same_day + after_days[:5]
                if window_bars:
                    lows = [
                        float(b.get("low") or b["close"])
                        for b in window_bars
                        if (_safe_float(b.get("low") or b.get("close")) or 0.0) > 0
                    ]
                    highs = [
                        float(b.get("high") or b["close"])
                        for b in window_bars
                        if (_safe_float(b.get("high") or b.get("close")) or 0.0) > 0
                    ]
                    if lows:
                        new_mae = round(((min(lows) - entry_px) / entry_px) * 100.0, 2)
                        if row.mae_pct != new_mae:
                            row.mae_pct = new_mae
                            changed = True
                    if highs:
                        new_mfe = round(((max(highs) - entry_px) / entry_px) * 100.0, 2)
                        if row.mfe_pct != new_mfe:
                            row.mfe_pct = new_mfe
                            changed = True

                settled, hit, _, _ = evaluate_signal_hit(
                    row.direction,
                    row.ret_eod_pct,
                    row.ret_t3_pct,
                    row.ret_t5_pct,
                    row.mae_pct,
                )
                if settled and row.outcome_hit != hit:
                    row.outcome_hit = hit
                    changed = True

                new_status = row.status
                if row.ret_t5_pct is not None:
                    new_status = "COMPLETE"
                elif row.ret_eod_pct is not None or row.ret_t3_pct is not None:
                    new_status = "PARTIAL"

                if new_status != row.status:
                    row.status = new_status
                    changed = True
                    if new_status == "COMPLETE":
                        completed += 1

            # Resolve T1-before-stop strictly on bars AFTER trigger_date
            if (
                row.stop_loss_price is not None
                and row.target_1_price is not None
                and row.t1_stop_outcome in (None, "OPEN")
                and after_days
            ):
                t1_out, res_d = resolve_t1_before_stop(
                    direction=row.direction,
                    entry_price=entry_px,
                    stop_loss_price=row.stop_loss_price,
                    target_1_price=row.target_1_price,
                    after_bars=after_days,
                )
                if t1_out in ("WIN", "LOSS"):
                    row.t1_stop_outcome = t1_out
                    row.t1_stop_resolved_date = res_d
                    changed = True
                    t1_resolved += 1
                elif row.t1_stop_outcome is None and t1_out == "OPEN":
                    row.t1_stop_outcome = "OPEN"
                    changed = True

            if changed:
                row.backfilled_at = now_utc.replace(tzinfo=None)
                updated += 1

        if updated > 0:
            db.commit()
        return {
            "checked": checked,
            "updated": updated,
            "completed": completed,
            "t1_resolved": t1_resolved,
            "max_settled_date": max_settled_str,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def compute_brier_calibration(
    items: Sequence[Dict[str, Any]],
    *,
    min_resolved: int = DEFAULT_MIN_RESOLVED_FOR_CALIBRATION,
) -> Dict[str, Any]:
    """Compute Brier probability calibration score, 4-bin reliability table & downward-only scale factor."""
    min_res = max(1, int(min_resolved or DEFAULT_MIN_RESOLVED_FOR_CALIBRATION))
    prob_calls: List[Dict[str, Any]] = []
    t1_wins = 0
    t1_losses = 0
    t1_open = 0

    for item in items:
        t1_out = str(item.get("t1_stop_outcome") or "").upper()
        if t1_out == "WIN":
            t1_wins += 1
        elif t1_out == "LOSS":
            t1_losses += 1
        elif t1_out == "OPEN":
            t1_open += 1

        p = _normalize_probability(item.get("p_pred"))
        if p is None:
            continue

        # Determine resolved binary outcome (1.0 = win, 0.0 = loss, None = open)
        outcome_val: Optional[float] = None
        resolved_date: Optional[str] = None
        basis: Optional[str] = None
        if t1_out in ("WIN", "LOSS"):
            outcome_val = 1.0 if t1_out == "WIN" else 0.0
            resolved_date = str(item.get("t1_stop_resolved_date") or item.get("trigger_date") or "")[:10] or None
            basis = "T1_BEFORE_STOP"
        elif t1_out == "OPEN":
            outcome_val = None
        elif item.get("stop_loss_price") is None and item.get("target_1_price") is None:
            if item.get("settled") and item.get("outcome_hit") is not None:
                outcome_val = 1.0 if bool(item.get("outcome_hit")) else 0.0
                resolved_date = str(item.get("trigger_date") or "")[:10] or None
                basis = "FORWARD_RETURN"

        prob_calls.append(
            {
                "p": p,
                "outcome": outcome_val,
                "resolved_date": resolved_date,
                "trigger_date": str(item.get("trigger_date") or "")[:10],
                "basis": basis,
            }
        )

    done = [c for c in prob_calls if c["outcome"] is not None]
    n_res = len(done)
    n_open = len(prob_calls) - n_res

    hit_rate: Optional[float] = None
    mean_p: Optional[float] = None
    brier: Optional[float] = None
    loss_streak = 0
    last_loss_date: Optional[str] = None

    if n_res > 0:
        hit_rate = round(sum(float(c["outcome"]) for c in done) / n_res, 4)
        mean_p = round(sum(float(c["p"]) for c in done) / n_res, 4)
        brier = round(sum((float(c["p"]) - float(c["outcome"])) ** 2 for c in done) / n_res, 4)

        ordered = sorted(
            done,
            key=lambda c: (c["resolved_date"] or c["trigger_date"] or ""),
            reverse=True,
        )
        for c in ordered:
            if float(c["outcome"]) >= 0.5:
                break
            loss_streak += 1
            if last_loss_date is None:
                last_loss_date = c["resolved_date"] or c["trigger_date"] or None

    calibration_active = bool(n_res >= min_res and mean_p is not None and mean_p > 0 and hit_rate is not None)
    downward_scale_factor = 1.0
    if calibration_active and hit_rate is not None and mean_p is not None and mean_p > 0:
        downward_scale_factor = round(min(1.0, max(0.05, hit_rate / mean_p)), 4)

    bins_out: List[Dict[str, Any]] = []
    for lo, hi, label in CALIBRATION_BINS:
        bucket = [c for c in done if lo <= float(c["p"]) < hi]
        cnt = len(bucket)
        wins = sum(1 for c in bucket if float(c["outcome"]) >= 0.5)
        b_mean_p = round(sum(float(c["p"]) for c in bucket) / cnt, 4) if cnt else None
        b_hit = round(wins / cnt, 4) if cnt else None
        gap = round(b_hit - b_mean_p, 4) if (b_hit is not None and b_mean_p is not None) else None
        bins_out.append(
            {
                "bin_label": label,
                "p_min": round(lo, 2),
                "p_max": round(min(hi, 1.0), 2),
                "count": cnt,
                "wins": wins,
                "mean_p_pred": b_mean_p,
                "actual_hit_rate": b_hit,
                "calibration_gap": gap,
            }
        )

    t1_settled = t1_wins + t1_losses
    return {
        "total_prob_calls": len(prob_calls),
        "resolved_count": n_res,
        "open_count": n_open,
        "min_resolved_for_correction": min_res,
        "calibration_active": calibration_active,
        "hit_rate": hit_rate,
        "mean_p_pred": mean_p,
        "brier_score": brier,
        "downward_scale_factor": downward_scale_factor,
        "loss_streak": loss_streak,
        "last_loss_date": last_loss_date,
        "t1_race_stats": {
            "resolved": t1_settled,
            "wins": t1_wins,
            "losses": t1_losses,
            "open": t1_open,
            "win_rate_pct": rate_pct_if_sufficient(
                t1_wins,
                t1_settled,
                minimum=MIN_WIN_RATE_SAMPLES,
            ),
            "win_rate_sample_sufficient": sample_is_sufficient(
                t1_settled,
                minimum=MIN_WIN_RATE_SAMPLES,
            ),
            "min_win_rate_samples": MIN_WIN_RATE_SAMPLES,
        },
        "bins": bins_out,
    }


def calibrate_win_probability(
    p_raw: float,
    calibration: Optional[Dict[str, Any]],
    *,
    min_resolved: int = DEFAULT_MIN_RESOLVED_FOR_CALIBRATION,
) -> Tuple[float, bool, str]:
    """Scale `p_raw` by `hit_rate / mean_p_pred` strictly downward once `resolved_count >= min_resolved`."""
    p_clean = _normalize_probability(p_raw)
    if p_clean is None:
        raise ValueError("p_raw must be a valid probability in (0, 1)")

    cal = calibration or {}
    n_res = int(cal.get("resolved_count") or 0)
    min_res = max(1, int(cal.get("min_resolved_for_correction") or min_resolved))
    hit_rate = _safe_float(cal.get("hit_rate"))
    mean_p = _safe_float(cal.get("mean_p_pred"))
    brier = _safe_float(cal.get("brier_score"))

    if n_res < min_res or hit_rate is None or mean_p is None or mean_p <= 0:
        return (
            p_clean,
            False,
            f"已结算样本 {n_res}/{min_res}（满 {min_res} 笔后启用向下校准），沿用原始胜率 {p_clean:.2f}",
        )

    scaled = max(0.01, min(0.99, p_clean * (hit_rate / mean_p)))
    p_cal = round(min(p_clean, scaled), 4)
    lowered = p_cal < p_clean - 1e-6
    brier_txt = f"{brier:.3f}" if brier is not None else "—"
    if lowered:
        return (
            p_cal,
            True,
            f"历史 {n_res} 笔结算命中率 {hit_rate:.2f} < 预测均值 {mean_p:.2f}（Brier {brier_txt}），胜率向下校准 {p_clean:.2f} -> {p_cal:.2f}",
        )
    return (
        p_cal,
        False,
        f"历史 {n_res} 笔结算命中率 {hit_rate:.2f} >= 预测均值 {mean_p:.2f}（Brier {brier_txt}），保持只降不升 {p_clean:.2f}",
    )


def _avg(vals: Sequence[Optional[float]]) -> Optional[float]:
    clean = [float(v) for v in vals if _safe_float(v) is not None]
    if not clean:
        return None
    return round(sum(clean) / len(clean), 2)


def get_signal_calibration_report(
    *,
    days: int = 180,
    symbol: Optional[str] = None,
    source: Optional[str] = None,
    signal_type: Optional[str] = None,
    min_resolved: int = DEFAULT_MIN_RESOLVED_FOR_CALIBRATION,
    include_simulations: bool = False,
) -> Dict[str, Any]:
    """Return Brier calibration scorecard, T1-before-stop race stats & 4-bin reliability curve."""
    ensure_signal_ledger_tables()
    norm_days = max(1, min(int(days or 180), 730))
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=norm_days - 1)).isoformat()

    db = SessionLocal()
    try:
        q = db.query(SignalLedgerEntry).filter(SignalLedgerEntry.trigger_date >= cutoff)
        if symbol and symbol.strip():
            q = q.filter(SignalLedgerEntry.symbol == symbol.strip().upper())
        if source and source.strip():
            q = q.filter(SignalLedgerEntry.source == source.strip().upper())
        if signal_type and signal_type.strip():
            q = q.filter(SignalLedgerEntry.signal_type == signal_type.strip().upper())

        rows = q.order_by(SignalLedgerEntry.triggered_at.desc(), SignalLedgerEntry.id.desc()).all()
        if not include_simulations:
            rows = [r for r in rows if not bool(getattr(r, "is_simulation", False))]
        items = [_serialize_entry(r) for r in rows]
        cal = compute_brier_calibration(items, min_resolved=min_resolved)
        return {
            "days": norm_days,
            "filters": {
                "symbol": symbol.strip().upper() if symbol and symbol.strip() else None,
                "source": source.strip().upper() if source and source.strip() else None,
                "signal_type": signal_type.strip().upper() if signal_type and signal_type.strip() else None,
            },
            "total_ledger_records": len(items),
            **cal,
        }
    finally:
        db.close()


def get_signal_ledger_summary(
    days: int = 30,
    limit: int = 50,
    *,
    include_simulations: bool = False,
) -> Dict[str, Any]:
    """Return recent ledger entries, separated LONG vs BEAR_DEFENSE stats, formal vs research breakdown & drift."""
    ensure_signal_ledger_tables()
    norm_days = max(1, min(int(days or 30), 365))
    norm_limit = max(1, min(int(limit or 50), 200))
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=norm_days - 1)).isoformat()

    db = SessionLocal()
    try:
        all_rows = (
            db.query(SignalLedgerEntry)
            .filter(SignalLedgerEntry.trigger_date >= cutoff)
            .order_by(SignalLedgerEntry.triggered_at.desc(), SignalLedgerEntry.id.desc())
            .all()
        )
        sim_excluded = sum(1 for r in all_rows if bool(getattr(r, "is_simulation", False)))
        rows = all_rows if include_simulations else [r for r in all_rows if not bool(getattr(r, "is_simulation", False))]
        items = [_serialize_entry(r) for r in rows]
        long_items = [x for x in items if x["direction"] == "LONG"]
        def_items = [x for x in items if x["direction"] == "BEAR_DEFENSE"]

        long_settled = [x for x in long_items if x["settled"]]
        long_wins = [x for x in long_settled if x["outcome_hit"] is True]
        def_settled = [x for x in def_items if x["settled"]]
        def_hits = [x for x in def_settled if x["outcome_hit"] is True]

        formal_items = [x for x in items if x.get("signal_tier") == "FORMAL"]
        research_items = [x for x in items if x.get("signal_tier") != "FORMAL"]
        drifts = [
            float(x["primary_ret_pct"]) - float(x["expected_return_pct"])
            for x in long_settled
            if x.get("primary_ret_pct") is not None and x.get("expected_return_pct") is not None
        ]
        avg_drift_pct = round(sum(drifts) / len(drifts), 2) if drifts else None

        calibration = compute_brier_calibration(items)

        return {
            "days": norm_days,
            "total_records": len(items),
            "simulations_excluded": sim_excluded,
            "formal_signals_count": len(formal_items),
            "research_candidates_count": len(research_items),
            "avg_expectation_drift_pct": avg_drift_pct,
            "settled_total": len(long_settled) + len(def_settled),
            "long_stats": {
                "total": len(long_items),
                "settled": len(long_settled),
                "wins": len(long_wins),
                "win_rate_pct": rate_pct_if_sufficient(
                    len(long_wins),
                    len(long_settled),
                    minimum=MIN_WIN_RATE_SAMPLES,
                ),
                "win_rate_sample_sufficient": sample_is_sufficient(
                    len(long_settled),
                    minimum=MIN_WIN_RATE_SAMPLES,
                ),
                "min_win_rate_samples": MIN_WIN_RATE_SAMPLES,
                "avg_eod_pct": _avg([x["ret_eod_pct"] for x in long_items]),
                "avg_t3_pct": _avg([x["ret_t3_pct"] for x in long_items]),
                "avg_t5_pct": _avg([x["ret_t5_pct"] for x in long_items]),
                "avg_mae_pct": _avg([x["mae_pct"] for x in long_items]),
                "avg_mfe_pct": _avg([x["mfe_pct"] for x in long_items]),
            },
            "defense_stats": {
                "total": len(def_items),
                "settled": len(def_settled),
                "effective_hits": len(def_hits),
                "effectiveness_pct": rate_pct_if_sufficient(
                    len(def_hits),
                    len(def_settled),
                    minimum=MIN_WIN_RATE_SAMPLES,
                ),
                "effectiveness_sample_sufficient": sample_is_sufficient(
                    len(def_settled),
                    minimum=MIN_WIN_RATE_SAMPLES,
                ),
                "min_win_rate_samples": MIN_WIN_RATE_SAMPLES,
                "avg_eod_pct": _avg([x["ret_eod_pct"] for x in def_items]),
                "avg_t3_pct": _avg([x["ret_t3_pct"] for x in def_items]),
                "avg_mae_pct": _avg([x["mae_pct"] for x in def_items]),
            },
            "calibration": calibration,
            "items": items[:norm_limit],
        }
    finally:
        db.close()
