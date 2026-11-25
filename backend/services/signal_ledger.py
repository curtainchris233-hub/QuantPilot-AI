"""Zero-Lookahead Signal Verification Ledger Service.

Records every triggered Price/SMA/Chanlun Trend alert idempotently and backfills
settled forward returns (EOD, T+3, T+5) plus MAE/MFE strictly after trading sessions close:
- Strict zero-lookahead: never fills T+3 or T+5 until 3 / 5 settled trading days have elapsed
  strictly after `trigger_date`.
- Strictly separates LONG win rate (primary_ret > 0) from BEAR_DEFENSE interception
  effectiveness (primary_ret < 0 or MAE <= -1.0%) — NEVER mixes both into one headline number.
"""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from database import Base, SessionLocal, engine
from models.signal_ledger import SignalLedgerEntry

logger = logging.getLogger(__name__)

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
    "VETO_BLOCK": "风控黑天鹅拦截",
}


def ensure_signal_ledger_tables() -> None:
    Base.metadata.create_all(bind=engine, tables=[SignalLedgerEntry.__table__])


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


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
    triggered_at: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """Idempotently record a triggered alert or trend signal into the ledger."""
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
            status="OPEN",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_entry(row)
    except Exception as exc:  # noqa: BLE001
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
    """Strictly zero-lookahead backfill of EOD, T+3, T+5 returns and MAE/MFE for OPEN/PARTIAL signals.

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
    bars_cache: Dict[str, List[Dict[str, Any]]] = {}

    try:
        rows = (
            db.query(SignalLedgerEntry)
            .filter(SignalLedgerEntry.status.in_(["OPEN", "PARTIAL"]))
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
                except Exception as exc:  # noqa: BLE001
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

            if changed:
                row.backfilled_at = now_utc.replace(tzinfo=None)
                updated += 1

        if updated > 0:
            db.commit()
        return {
            "checked": checked,
            "updated": updated,
            "completed": completed,
            "max_settled_date": max_settled_str,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _avg(vals: Sequence[Optional[float]]) -> Optional[float]:
    clean = [float(v) for v in vals if _safe_float(v) is not None]
    if not clean:
        return None
    return round(sum(clean) / len(clean), 2)


def get_signal_ledger_summary(days: int = 30, limit: int = 50) -> Dict[str, Any]:
    """Return recent ledger entries and strictly separated LONG vs BEAR_DEFENSE statistics."""
    ensure_signal_ledger_tables()
    norm_days = max(1, min(int(days or 30), 365))
    norm_limit = max(1, min(int(limit or 50), 200))
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=norm_days - 1)).isoformat()

    db = SessionLocal()
    try:
        rows = (
            db.query(SignalLedgerEntry)
            .filter(SignalLedgerEntry.trigger_date >= cutoff)
            .order_by(SignalLedgerEntry.triggered_at.desc(), SignalLedgerEntry.id.desc())
            .all()
        )
        items = [_serialize_entry(r) for r in rows]
        long_items = [x for x in items if x["direction"] == "LONG"]
        def_items = [x for x in items if x["direction"] == "BEAR_DEFENSE"]

        long_settled = [x for x in long_items if x["settled"]]
        long_wins = [x for x in long_settled if x["outcome_hit"] is True]
        def_settled = [x for x in def_items if x["settled"]]
        def_hits = [x for x in def_settled if x["outcome_hit"] is True]

        return {
            "days": norm_days,
            "total_records": len(items),
            "settled_total": len(long_settled) + len(def_settled),
            "long_stats": {
                "total": len(long_items),
                "settled": len(long_settled),
                "wins": len(long_wins),
                "win_rate_pct": round((len(long_wins) / len(long_settled)) * 100.0, 1) if long_settled else None,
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
                "effectiveness_pct": round((len(def_hits) / len(def_settled)) * 100.0, 1) if def_settled else None,
                "avg_eod_pct": _avg([x["ret_eod_pct"] for x in def_items]),
                "avg_t3_pct": _avg([x["ret_t3_pct"] for x in def_items]),
                "avg_mae_pct": _avg([x["mae_pct"] for x in def_items]),
            },
            "items": items[:norm_limit],
        }
    finally:
        db.close()
