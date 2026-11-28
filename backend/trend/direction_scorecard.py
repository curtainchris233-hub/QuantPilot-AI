"""Frozen 12-Bar Direction Scorecard Service (Q02 / F16 / A24).

Implements the Trend Workbench directional ledger:
- Freezes publish-time symbol, timeframe (1h/4h/1d/1wk/1mo), direction (UP/DOWN/NEUTRAL),
  anchor_price, stop_price, target_price, rule_version, snapshot_sha256, and replay_cutoff_utc.
- Evaluates strictly after 12 completed post-publish bars in the matching timeframe/market
  (never counting weekends, holidays, unclosed bars, or raw calendar days as completed equity bars).
- Resolves same-bar TP+SL dual-touches conservatively via `resolve_intrabar_stop_and_target`
  (stop-first, never optimistically awarding TP).
- Preserves NEUTRAL calls separately and NEVER drops failed/missed calls from directional hit_rate.
- Supports bidirectional chart <-> scorecard deep-link via `replay_cutoff_utc` and `chart_deeplink`.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import logging
import math
import statistics
import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import uuid

from backtest.execution_model import resolve_intrabar_stop_and_target
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from models.direction_scorecard import DirectionScorecardEntry
from security.local_auth import QuantPilotHttpError
from services.market_calendar import is_trading_day, market_for_symbol_market

logger = logging.getLogger(__name__)

EVAL_HORIZON_BARS = 12
VALID_DIRECTIONS = frozenset({"UP", "DOWN", "NEUTRAL"})
VALID_EVAL_STATUSES = frozenset(
    {"PENDING", "MATURED", "INSUFFICIENT_DATA", "NON_TRADING", "INVALIDATED"}
)
TIMEFRAME_NORMALIZE_MAP: Dict[str, str] = {
    "1h": "1h",
    "60m": "1h",
    "4h": "4h",
    "240m": "4h",
    "1d": "1d",
    "1wk": "1wk",
    "1w": "1wk",
    "1mo": "1mo",
}
TIMEFRAME_TO_GATEWAY_INTERVAL: Dict[str, str] = {
    "1h": "60m",
    "4h": "4h",
    "1d": "1d",
    "1wk": "1wk",
    "1mo": "1mo",
}

_scorecard_schema_lock = threading.Lock()
_scorecard_tables_ready_engine_id: Optional[int] = None


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def ensure_scorecard_tables(target_engine: Any = None) -> None:
    """Idempotently create direction_scorecard_entries table on active database.engine."""
    global _scorecard_tables_ready_engine_id
    import database

    eng = target_engine or database.engine
    if target_engine is None and _scorecard_tables_ready_engine_id == id(eng):
        return
    with _scorecard_schema_lock:
        if target_engine is None and _scorecard_tables_ready_engine_id == id(eng):
            return
        database.Base.metadata.create_all(
            bind=eng,
            tables=[DirectionScorecardEntry.__table__],
        )
        if target_engine is None:
            _scorecard_tables_ready_engine_id = id(eng)


def normalize_timeframe(raw: Optional[str]) -> str:
    cleaned = str(raw or "1d").strip().lower()
    norm = TIMEFRAME_NORMALIZE_MAP.get(cleaned)
    if norm is None:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_TIMEFRAME",
            detail=f"Unsupported scorecard timeframe: {raw!r}. Expected one of 1h, 4h, 1d, 1wk, 1mo.",
        )
    return norm


def normalize_direction(raw: Optional[str]) -> str:
    cleaned = str(raw or "").strip().upper()
    if cleaned not in VALID_DIRECTIONS:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_DIRECTION",
            detail=f"Unsupported scorecard direction: {raw!r}. Expected one of UP, DOWN, NEUTRAL.",
        )
    return cleaned


def _parse_iso_utc(raw: Optional[str], *, default_now: bool = True) -> Tuple[datetime, str]:
    if raw is None or not str(raw).strip():
        if not default_now:
            raise QuantPilotHttpError(
                status_code=422,
                code="INVALID_TIMESTAMP",
                detail="Timestamp is required.",
            )
        now = datetime.now(timezone.utc)
        return now, now.isoformat().replace("+00:00", "Z")

    s = str(raw).strip()
    try:
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            dt = datetime.fromisoformat(f"{s}T00:00:00+00:00")
        else:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt, dt.isoformat().replace("+00:00", "Z")
    except ValueError as exc:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_TIMESTAMP",
            detail=f"Invalid ISO-8601 UTC timestamp: {raw!r}",
        ) from exc


def _row_to_dict(row: DirectionScorecardEntry) -> Dict[str, Any]:
    evidence = None
    if row.evidence_json:
        try:
            evidence = json.loads(row.evidence_json)
        except Exception:
            evidence = None
    eval_detail = None
    if row.eval_detail_json:
        try:
            eval_detail = json.loads(row.eval_detail_json)
        except Exception:
            eval_detail = None

    gw_iv = TIMEFRAME_TO_GATEWAY_INTERVAL.get(row.timeframe, row.timeframe)
    chart_deeplink = (
        f"/trend?symbol={row.symbol}&interval={gw_iv}"
        f"&replay_cutoff_utc={row.replay_cutoff_utc}&judgment_id={row.judgment_id}"
    )

    return {
        "id": row.judgment_id,
        "judgment_id": row.judgment_id,
        "symbol": row.symbol,
        "market": row.market,
        "timeframe": row.timeframe,
        "direction": row.direction,
        "anchor_price": float(row.anchor_price),
        "stop_price": float(row.stop_price) if row.stop_price is not None else None,
        "target_price": float(row.target_price) if row.target_price is not None else None,
        "rule_version": row.rule_version,
        "snapshot_sha256": row.snapshot_sha256,
        "invalidation_condition": row.invalidation_condition,
        "evidence": evidence,
        "published_at_utc": row.published_at_utc,
        "replay_cutoff_utc": row.replay_cutoff_utc,
        "chart_deeplink": chart_deeplink,
        "eval_horizon_bars": int(row.eval_horizon_bars),
        "eval_status": row.eval_status,
        "status": row.eval_status,
        "completed_bars_count": int(row.completed_bars_count),
        "matured_bar_date": row.matured_bar_date,
        "eval_close_price": float(row.eval_close_price) if row.eval_close_price is not None else None,
        "return_pct": float(row.return_pct) if row.return_pct is not None else None,
        "signed_return_pct": float(row.signed_return_pct) if row.signed_return_pct is not None else None,
        "mfe": float(row.mfe) if row.mfe is not None else None,
        "mae": float(row.mae) if row.mae is not None else None,
        "first_touch": row.first_touch,
        "ambiguous_touch": bool(row.ambiguous_touch),
        "hit": row.hit,
        "naive_up_hit": row.naive_up_hit,
        "eval_detail": eval_detail,
        "evaluated_at_utc": row.evaluated_at_utc,
        "created_at_utc": row.created_at_utc,
    }


def freeze_direction_judgment(
    *,
    symbol: str,
    timeframe: str = "1d",
    direction: str,
    anchor_price: float,
    stop_price: Optional[float] = None,
    target_price: Optional[float] = None,
    rule_version: str = "chanlun_v45",
    snapshot_sha256: str = "",
    published_at_utc: Optional[str] = None,
    replay_cutoff_utc: Optional[str] = None,
    invalidation_condition: Optional[str] = None,
    evidence: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Create and persist an immutable PENDING 12-bar directional judgment record."""
    import database

    try:
        ident = resolve_symbol_identity(symbol)
    except InvalidSymbolError as exc:
        raise QuantPilotHttpError(
            status_code=400,
            code="INVALID_SYMBOL",
            detail=str(exc),
        ) from exc

    canonical = ident["canonical"]
    cal_market = market_for_symbol_market(ident["market"])
    norm_tf = normalize_timeframe(timeframe)
    norm_dir = normalize_direction(direction)

    try:
        anchor_px = float(anchor_price)
    except (TypeError, ValueError) as exc:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_ANCHOR_PRICE",
            detail="anchor_price must be a finite positive number.",
        ) from exc
    if not math.isfinite(anchor_px) or anchor_px <= 0:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_ANCHOR_PRICE",
            detail="anchor_price must be > 0.",
        )

    stop_px: Optional[float] = None
    if stop_price is not None:
        stop_px = float(stop_price)
        if not math.isfinite(stop_px) or stop_px <= 0:
            raise QuantPilotHttpError(
                status_code=422,
                code="INVALID_STOP_PRICE",
                detail="stop_price must be a finite positive number when provided.",
            )

    target_px: Optional[float] = None
    if target_price is not None:
        target_px = float(target_price)
        if not math.isfinite(target_px) or target_px <= 0:
            raise QuantPilotHttpError(
                status_code=422,
                code="INVALID_TARGET_PRICE",
                detail="target_price must be a finite positive number when provided.",
            )

    _pub_dt, pub_iso = _parse_iso_utc(published_at_utc, default_now=True)
    if replay_cutoff_utc is not None and str(replay_cutoff_utc).strip():
        _, cutoff_iso = _parse_iso_utc(replay_cutoff_utc, default_now=False)
    else:
        cutoff_iso = pub_iso

    clean_rule = str(rule_version or "chanlun_v45").strip()[:64] or "chanlun_v45"
    clean_snap = str(snapshot_sha256 or "").strip()[:64] or ("0" * 64)
    judgment_id = f"sc_{uuid.uuid4().hex[:16]}"
    now_iso = _utc_iso_now()

    ensure_scorecard_tables()
    db = database.SessionLocal()
    try:
        row = DirectionScorecardEntry(
            judgment_id=judgment_id,
            symbol=canonical,
            market=cal_market,
            timeframe=norm_tf,
            direction=norm_dir,
            anchor_price=round(anchor_px, 6),
            stop_price=round(stop_px, 6) if stop_px is not None else None,
            target_price=round(target_px, 6) if target_px is not None else None,
            rule_version=clean_rule,
            snapshot_sha256=clean_snap,
            invalidation_condition=(
                str(invalidation_condition).strip()[:255] if invalidation_condition else None
            ),
            evidence_json=(
                json.dumps(dict(evidence), sort_keys=True, ensure_ascii=False)
                if evidence is not None
                else None
            ),
            published_at_utc=pub_iso,
            replay_cutoff_utc=cutoff_iso,
            eval_horizon_bars=EVAL_HORIZON_BARS,
            eval_status="PENDING",
            completed_bars_count=0,
            ambiguous_touch=False,
            created_at_utc=now_iso,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        item = _row_to_dict(row)
        return {"judgment": item, **item}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _extract_bar_day_and_ts(bar: Mapping[str, Any]) -> Tuple[Optional[str], Optional[datetime]]:
    raw_end = bar.get("bar_end_utc")
    raw_start = bar.get("bar_start_utc")
    raw_date = bar.get("date") or bar.get("label") or bar.get("time")

    ts_dt: Optional[datetime] = None
    for cand in (raw_end, raw_start, raw_date):
        if cand is None or not str(cand).strip():
            continue
        s = str(cand).strip()
        try:
            if len(s) == 10 and s[4] == "-" and s[7] == "-":
                dt = datetime.fromisoformat(f"{s}T23:59:59+00:00")
            else:
                dt = datetime.fromisoformat(s.replace(" ", "T").replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                dt = dt.astimezone(timezone.utc)
            ts_dt = dt
            break
        except ValueError:
            continue

    day_str: Optional[str] = None
    if raw_date is not None and len(str(raw_date).strip()) >= 10:
        cand_day = str(raw_date).strip()[:10]
        if cand_day[4:5] == "-" and cand_day[7:8] == "-":
            day_str = cand_day
    if day_str is None and ts_dt is not None:
        day_str = ts_dt.date().isoformat()
    return day_str, ts_dt


def _is_completed_valid_bar(
    bar: Mapping[str, Any],
    *,
    market: str,
    timeframe: str,
) -> Tuple[bool, Optional[str]]:
    # 1. Exclude unclosed / forming bars
    if "closed" in bar and bar["closed"] is False:
        return False, "UNCLOSED"
    if "is_closed" in bar and bar["is_closed"] is False:
        return False, "UNCLOSED"

    # 2. Exclude suspended / zero-volume bars
    try:
        vol = float(bar.get("volume") if bar.get("volume") is not None else 1.0)
    except (TypeError, ValueError):
        vol = 0.0
    if not math.isfinite(vol) or vol <= 0.0:
        return False, "ZERO_VOLUME"

    # 3. Validate OHLC finiteness
    try:
        o = float(bar["open"])
        h = float(bar["high"])
        l = float(bar["low"])
        c = float(bar["close"])
    except (KeyError, TypeError, ValueError):
        return False, "MALFORMED_OHLC"
    if not all(math.isfinite(x) and x > 0 for x in (o, h, l, c)):
        return False, "INVALID_OHLC"

    # 4. Exclude weekends / explicit holiday placeholders on equity markets (never for 24x7 CRYPTO)
    day_str, _ = _extract_bar_day_and_ts(bar)
    if market != "CRYPTO" and day_str:
        try:
            d_obj = date.fromisoformat(day_str)
            if d_obj.weekday() >= 5:
                return False, "WEEKEND"
            if bar.get("is_holiday") is True:
                return False, "HOLIDAY"
        except ValueError:
            return False, "INVALID_DATE"

    return True, None


def _select_post_publish_completed_bars(
    bars: Sequence[Mapping[str, Any]],
    *,
    published_at_utc: str,
    market: str,
    timeframe: str,
) -> Tuple[List[Dict[str, Any]], int]:
    """Filter strictly completed post-publish bars in chronological order without counting non-trading days."""
    pub_dt, _ = _parse_iso_utc(published_at_utc, default_now=False)
    pub_day = pub_dt.date().isoformat()
    is_intraday = timeframe in ("1h", "4h")

    selected: List[Tuple[str, Dict[str, Any]]] = []
    skipped_non_trading = 0

    for b in bars:
        ok, reason = _is_completed_valid_bar(b, market=market, timeframe=timeframe)
        if not ok:
            if reason in ("WEEKEND", "HOLIDAY", "ZERO_VOLUME"):
                skipped_non_trading += 1
            continue

        day_str, bar_dt = _extract_bar_day_and_ts(b)
        if is_intraday:
            if bar_dt is None:
                continue
            if bar_dt <= pub_dt:
                continue
            sort_key = bar_dt.isoformat()
        else:
            if day_str is None:
                continue
            if day_str <= pub_day:
                continue
            sort_key = day_str

        selected.append((sort_key, dict(b)))

    selected.sort(key=lambda pair: pair[0])
    # Deduplicate by sort_key keeping latest revision
    dedup: Dict[str, Dict[str, Any]] = {}
    for sk, b_dict in selected:
        dedup[sk] = b_dict
    return list(dedup.values()), skipped_non_trading


def _fetch_bars_for_scorecard(symbol: str, timeframe: str) -> List[Dict[str, Any]]:
    from data_gateway.gateway import gateway

    gw_iv = TIMEFRAME_TO_GATEWAY_INTERVAL.get(timeframe, "1d")
    period_hint = "3mo" if gw_iv in ("60m", "4h") else "2y"

    bars: List[Dict[str, Any]] = []
    if gw_iv == "1d":
        for refresh_flag in (True, False):
            try:
                bars = (
                    gateway.get_historical_bars(
                        symbol,
                        period="2y",
                        interval="1d",
                        force_refresh=refresh_flag,
                        closed_only=True,
                    )
                    or []
                )
                if bars:
                    break
            except Exception:
                bars = []
    if not bars:
        for refresh_flag in (True, False):
            try:
                bars, _prov = gateway.get_trend_bars(
                    symbol,
                    interval=gw_iv,
                    period=period_hint,
                    force_refresh=refresh_flag,
                )
                if bars:
                    break
            except Exception:
                bars = []
    if not bars:
        try:
            from storage.local_market_store import local_market_store

            snap = local_market_store.query_snapshot(
                symbol,
                interval=timeframe,
                adjustment=None,
                include_user_imported=False,
            )
            if snap and snap.get("bars"):
                bars = list(snap["bars"])
        except Exception:
            bars = []
    return list(bars)


def _evaluate_12_bar_window(
    row: DirectionScorecardEntry,
    window: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Compute exact 12-bar scorecard metrics using conservative stop-first dual-touch resolution."""
    anchor = float(row.anchor_price)
    direction = str(row.direction).upper()
    stop_px = float(row.stop_price) if row.stop_price is not None else None
    target_px = float(row.target_price) if row.target_price is not None else None

    end_bar = window[-1]
    end_close = float(end_bar["close"])
    end_day, _ = _extract_bar_day_and_ts(end_bar)
    raw_ret_pct = ((end_close - anchor) / anchor) * 100.0
    naive_up_hit = bool(end_close > anchor)

    highs = [float(b["high"]) for b in window]
    lows = [float(b["low"]) for b in window]

    if direction == "NEUTRAL":
        mfe_pct = max(0.0, ((max(highs) - anchor) / anchor) * 100.0)
        mae_pct = min(0.0, ((min(lows) - anchor) / anchor) * 100.0)
        return {
            "matured_bar_date": str(end_bar.get("date") or end_day or ""),
            "eval_close_price": round(end_close, 6),
            "return_pct": round(raw_ret_pct, 4),
            "signed_return_pct": round(raw_ret_pct, 4),
            "mfe": round(mfe_pct, 4),
            "mae": round(mae_pct, 4),
            "first_touch": "NEUTRAL_BAND",
            "ambiguous_touch": False,
            "hit": None,
            "naive_up_hit": naive_up_hit,
            "detail": {
                "horizon_bars": len(window),
                "touch_bar_index": None,
                "resolution_rule": "NEUTRAL_OBSERVATION",
            },
        }

    is_down = direction == "DOWN"
    side = "SHORT" if is_down else "LONG"
    signed_ret_pct = -raw_ret_pct if is_down else raw_ret_pct

    if is_down:
        mfe_pct = ((anchor - min(lows)) / anchor) * 100.0
        mae_pct = ((anchor - max(highs)) / anchor) * 100.0
    else:
        mfe_pct = ((max(highs) - anchor) / anchor) * 100.0
        mae_pct = ((min(lows) - anchor) / anchor) * 100.0

    first_touch = "NONE"
    ambiguous_touch = False
    touch_bar_index: Optional[int] = None
    resolution_rule = "HORIZON_CLOSE"

    for idx_b, bar in enumerate(window):
        res = resolve_intrabar_stop_and_target(
            open_price=float(bar["open"]),
            high_price=float(bar["high"]),
            low_price=float(bar["low"]),
            stop_price=stop_px,
            target_price=target_px,
            side=side,
        )
        if res["outcome"] != "NONE":
            touch_bar_index = idx_b
            resolution_rule = str(res["resolution_rule"])
            if res["ambiguous_bar"]:
                first_touch = "AMBIGUOUS_CONSERVATIVE"
                ambiguous_touch = True
            elif res["outcome"] == "STOP_FIRST":
                first_touch = "SL"
            elif res["outcome"] in ("TARGET_HIT", "PARTIAL_TARGET"):
                first_touch = "TP"
            break

    if first_touch == "TP":
        hit = True
    elif first_touch in ("SL", "AMBIGUOUS_CONSERVATIVE"):
        hit = False
    else:
        hit = bool(end_close < anchor) if is_down else bool(end_close > anchor)

    return {
        "matured_bar_date": str(end_bar.get("date") or end_day or ""),
        "eval_close_price": round(end_close, 6),
        "return_pct": round(raw_ret_pct, 4),
        "signed_return_pct": round(signed_ret_pct, 4),
        "mfe": round(mfe_pct, 4),
        "mae": round(mae_pct, 4),
        "first_touch": first_touch,
        "ambiguous_touch": ambiguous_touch,
        "hit": hit,
        "naive_up_hit": naive_up_hit,
        "detail": {
            "horizon_bars": len(window),
            "touch_bar_index": touch_bar_index,
            "resolution_rule": resolution_rule,
        },
    }


def evaluate_direction_scorecard(
    *,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
    judgment_id: Optional[str] = None,
    bars_override: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate pending scorecard judgments strictly after 12 completed post-publish bars."""
    import database

    canon_sym: Optional[str] = None
    if symbol and str(symbol).strip():
        try:
            canon_sym = resolve_symbol_identity(symbol)["canonical"]
        except InvalidSymbolError as exc:
            raise QuantPilotHttpError(
                status_code=400,
                code="INVALID_SYMBOL",
                detail=str(exc),
            ) from exc

    norm_tf: Optional[str] = None
    if timeframe and str(timeframe).strip():
        norm_tf = normalize_timeframe(timeframe)

    ensure_scorecard_tables()
    now_iso = _utc_iso_now()

    db = database.SessionLocal()
    try:
        q = db.query(DirectionScorecardEntry).filter(
            DirectionScorecardEntry.eval_status.in_(("PENDING", "NON_TRADING", "INSUFFICIENT_DATA"))
        )
        if canon_sym:
            q = q.filter(DirectionScorecardEntry.symbol == canon_sym)
        if norm_tf:
            q = q.filter(DirectionScorecardEntry.timeframe == norm_tf)
        if judgment_id and str(judgment_id).strip():
            q = q.filter(DirectionScorecardEntry.judgment_id == str(judgment_id).strip())

        pending_rows = q.order_by(DirectionScorecardEntry.id.asc()).all()
        bars_cache: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}

        matured_now = 0
        still_pending = 0
        non_trading_count = 0
        insufficient_count = 0
        updated_items: List[Dict[str, Any]] = []

        for row in pending_rows:
            key = (row.symbol, row.timeframe)
            if bars_override is not None:
                series = [dict(b) for b in bars_override]
            else:
                if key not in bars_cache:
                    bars_cache[key] = _fetch_bars_for_scorecard(row.symbol, row.timeframe)
                series = bars_cache[key]

            post_bars, skipped_non_trading = _select_post_publish_completed_bars(
                series,
                published_at_utc=row.published_at_utc,
                market=row.market,
                timeframe=row.timeframe,
            )
            horizon = max(1, int(row.eval_horizon_bars or EVAL_HORIZON_BARS))
            row.completed_bars_count = min(horizon, len(post_bars))
            row.evaluated_at_utc = now_iso

            if len(post_bars) >= horizon:
                outcome = _evaluate_12_bar_window(row, post_bars[:horizon])
                row.eval_status = "MATURED"
                row.completed_bars_count = horizon
                row.matured_bar_date = outcome["matured_bar_date"]
                row.eval_close_price = outcome["eval_close_price"]
                row.return_pct = outcome["return_pct"]
                row.signed_return_pct = outcome["signed_return_pct"]
                row.mfe = outcome["mfe"]
                row.mae = outcome["mae"]
                row.first_touch = outcome["first_touch"]
                row.ambiguous_touch = bool(outcome["ambiguous_touch"])
                row.hit = outcome["hit"]
                row.naive_up_hit = outcome["naive_up_hit"]
                detail_obj = {
                    **outcome["detail"],
                    "skipped_non_trading_bars": skipped_non_trading,
                }
                row.eval_detail_json = json.dumps(detail_obj, sort_keys=True, ensure_ascii=False)
                matured_now += 1
            else:
                pub_dt, _ = _parse_iso_utc(row.published_at_utc, default_now=False)
                is_sess, cal_mode = is_trading_day(row.market, pub_dt.date())
                if len(post_bars) == 0 and row.market != "CRYPTO" and not is_sess:
                    row.eval_status = "NON_TRADING"
                    non_trading_count += 1
                elif len(series) == 0:
                    row.eval_status = "PENDING"
                    still_pending += 1
                else:
                    row.eval_status = "PENDING"
                    still_pending += 1
                row.eval_detail_json = json.dumps(
                    {
                        "horizon_bars": horizon,
                        "completed_post_publish_bars": len(post_bars),
                        "bars_remaining": max(0, horizon - len(post_bars)),
                        "skipped_non_trading_bars": skipped_non_trading,
                        "calendar_mode": cal_mode,
                    },
                    sort_keys=True,
                    ensure_ascii=False,
                )

            updated_items.append(_row_to_dict(row))

        db.commit()
        return {
            "evaluated_count": len(pending_rows),
            "matured_count": matured_now,
            "pending_count": still_pending,
            "non_trading_count": non_trading_count,
            "insufficient_data_count": insufficient_count,
            "evaluated_at_utc": now_iso,
            "items": updated_items,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _build_scorecard_summary(rows: Sequence[DirectionScorecardEntry]) -> Dict[str, Any]:
    total = len(rows)
    status_counts = {st: 0 for st in ("PENDING", "MATURED", "INSUFFICIENT_DATA", "NON_TRADING", "INVALIDATED")}
    for r in rows:
        st = str(r.eval_status or "PENDING")
        status_counts[st] = status_counts.get(st, 0) + 1

    neutral_rows = [r for r in rows if r.direction == "NEUTRAL"]
    matured_rows = [r for r in rows if r.eval_status == "MATURED"]
    dir_matured = [r for r in matured_rows if r.direction in ("UP", "DOWN")]

    hit_count = sum(1 for r in dir_matured if r.hit is True)
    miss_count = len(dir_matured) - hit_count
    hit_rate: Optional[float] = round(hit_count / len(dir_matured), 4) if dir_matured else None

    naive_hits = sum(1 for r in dir_matured if r.naive_up_hit is True)
    naive_always_up_hit_rate: Optional[float] = (
        round(naive_hits / len(dir_matured), 4) if dir_matured else None
    )

    signed_rets = [float(r.signed_return_pct) for r in dir_matured if r.signed_return_pct is not None]
    mfes = [float(r.mfe) for r in dir_matured if r.mfe is not None]
    maes = [float(r.mae) for r in dir_matured if r.mae is not None]

    tp_first_count = sum(1 for r in dir_matured if r.first_touch == "TP")
    sl_first_count = sum(1 for r in dir_matured if r.first_touch in ("SL", "AMBIGUOUS_CONSERVATIVE"))
    ambiguous_touch_count = sum(1 for r in matured_rows if bool(r.ambiguous_touch))

    return {
        "eval_horizon_bars": EVAL_HORIZON_BARS,
        "total_count": total,
        "pending_count": status_counts["PENDING"],
        "matured_count": status_counts["MATURED"],
        "insufficient_data_count": status_counts["INSUFFICIENT_DATA"],
        "non_trading_count": status_counts["NON_TRADING"],
        "invalidated_count": status_counts["INVALIDATED"],
        "neutral_count": len(neutral_rows),
        "matured_neutral_count": sum(1 for r in neutral_rows if r.eval_status == "MATURED"),
        "directional_matured_count": len(dir_matured),
        "hit_count": hit_count,
        "miss_count": miss_count,
        "hit_rate": hit_rate,
        "mean_signed_return_pct": round(statistics.mean(signed_rets), 4) if signed_rets else None,
        "median_signed_return_pct": round(statistics.median(signed_rets), 4) if signed_rets else None,
        "avg_mfe_pct": round(statistics.mean(mfes), 4) if mfes else None,
        "avg_mae_pct": round(statistics.mean(maes), 4) if maes else None,
        "tp_first_count": tp_first_count,
        "sl_first_count": sl_first_count,
        "ambiguous_touch_count": ambiguous_touch_count,
        "naive_baseline": {
            "strategy": "ALWAYS_UP_12_BAR",
            "hit_rate": naive_always_up_hit_rate,
            "sample_count": len(dir_matured),
        },
        "denominator_policy": "ALL_MATURED_DIRECTIONAL_RETAINED_NEUTRAL_SEPARATED",
    }


def get_direction_scorecard(
    *,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 200,
) -> Dict[str, Any]:
    """Return frozen 12-bar direction scorecard summary and individual ledger items."""
    import database

    canon_sym: Optional[str] = None
    if symbol and str(symbol).strip():
        try:
            canon_sym = resolve_symbol_identity(symbol)["canonical"]
        except InvalidSymbolError as exc:
            raise QuantPilotHttpError(
                status_code=400,
                code="INVALID_SYMBOL",
                detail=str(exc),
            ) from exc

    norm_tf: Optional[str] = None
    if timeframe and str(timeframe).strip():
        norm_tf = normalize_timeframe(timeframe)

    norm_status: Optional[str] = None
    if status and str(status).strip():
        st_up = str(status).strip().upper()
        if st_up not in VALID_EVAL_STATUSES:
            raise QuantPilotHttpError(
                status_code=422,
                code="INVALID_EVAL_STATUS",
                detail=f"Unsupported eval_status filter: {status!r}",
            )
        norm_status = st_up

    ensure_scorecard_tables()
    bounded = max(1, min(int(limit or 200), 500))
    db = database.SessionLocal()
    try:
        q = db.query(DirectionScorecardEntry)
        if canon_sym:
            q = q.filter(DirectionScorecardEntry.symbol == canon_sym)
        if norm_tf:
            q = q.filter(DirectionScorecardEntry.timeframe == norm_tf)
        if norm_status:
            q = q.filter(DirectionScorecardEntry.eval_status == norm_status)

        all_matching = q.order_by(DirectionScorecardEntry.id.desc()).all()
        summary = _build_scorecard_summary(all_matching)
        page_rows = all_matching[:bounded]
        items = [_row_to_dict(r) for r in page_rows]

        return {
            "symbol": canon_sym,
            "timeframe": norm_tf,
            "eval_horizon_bars": EVAL_HORIZON_BARS,
            "count": len(items),
            "hit_rate": summary["hit_rate"],
            "neutral_count": summary["neutral_count"],
            "summary": summary,
            "items": items,
            "judgments": items,
        }
    finally:
        db.close()


def get_direction_judgment(judgment_id: str) -> Dict[str, Any]:
    """Fetch a single frozen directional judgment by judgment_id."""
    import database

    ensure_scorecard_tables()
    db = database.SessionLocal()
    try:
        row = (
            db.query(DirectionScorecardEntry)
            .filter(DirectionScorecardEntry.judgment_id == str(judgment_id).strip())
            .first()
        )
        if row is None:
            raise QuantPilotHttpError(
                status_code=404,
                code="JUDGMENT_NOT_FOUND",
                detail="JUDGMENT_NOT_FOUND",
            )
        return _row_to_dict(row)
    finally:
        db.close()
