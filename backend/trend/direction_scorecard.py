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

from datetime import date, datetime, timedelta, timezone
import json
import logging
import math
import statistics
import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import inspect as sa_inspect, text as sa_text

from backtest.execution_model import (
    resolve_intrabar_stop_and_target,
    round_trip_cost_ratio,
)
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from models.direction_scorecard import DirectionScorecardEntry
from security.local_auth import QuantPilotHttpError
from services.market_calendar import (
    MARKET_TZ,
    _session_bounds_utc,
    is_trading_day,
    market_for_symbol_market,
    next_session,
    session_close_utc,
)

logger = logging.getLogger(__name__)

EVAL_HORIZON_BARS = 12
EXTENDED_BAR_HORIZONS: Tuple[int, ...] = (1, 3, 5, 12)
TRADING_DAY_HORIZONS: Tuple[int, ...] = (1, 2, 3, 4, 5)
VALID_DIRECTIONS = frozenset({"UP", "DOWN", "NEUTRAL"})
VALID_SOURCE_KINDS = frozenset({"BACKTEST", "HISTORICAL_BACKFILL", "FORWARD_PAPER", "MANUAL_ACTUAL"})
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
    """Idempotently create `direction_scorecard_entries` table and additive columns on active engine."""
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
        try:
            cols = {c["name"] for c in sa_inspect(eng).get_columns("direction_scorecard_entries")}
            migrations = [
                ("source_kind", "ALTER TABLE direction_scorecard_entries ADD COLUMN source_kind VARCHAR(32) NOT NULL DEFAULT 'FORWARD_PAPER'"),
                ("entry_zone_low", "ALTER TABLE direction_scorecard_entries ADD COLUMN entry_zone_low FLOAT"),
                ("entry_zone_high", "ALTER TABLE direction_scorecard_entries ADD COLUMN entry_zone_high FLOAT"),
                ("trigger_price", "ALTER TABLE direction_scorecard_entries ADD COLUMN trigger_price FLOAT"),
            ]
            for col_name, ddl in migrations:
                if col_name not in cols:
                    with eng.begin() as conn:
                        conn.execute(sa_text(ddl))
        except Exception as exc:
            logger.warning("Scorecard additive column migration warning: %s", exc)
        if target_engine is None:
            _scorecard_tables_ready_engine_id = id(eng)


def normalize_source_kind(raw: Optional[str]) -> str:
    cleaned = str(raw or "FORWARD_PAPER").strip().upper()
    if not cleaned:
        return "FORWARD_PAPER"
    if cleaned not in VALID_SOURCE_KINDS:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_SOURCE_KIND",
            detail=f"Unsupported scorecard source_kind: {raw!r}. Expected one of {sorted(VALID_SOURCE_KINDS)}.",
        )
    return cleaned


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
    stock_deeplink = (
        f"/stock/{row.symbol}?interval={row.timeframe}"
        f"&replay_cutoff_utc={row.replay_cutoff_utc}&judgment_id={row.judgment_id}"
    )

    detail_dict = eval_detail if isinstance(eval_detail, dict) else {}
    plan_out = detail_dict.get("plan_outcome") if isinstance(detail_dict.get("plan_outcome"), dict) else None
    factual_order = (
        detail_dict.get("factual_order")
        or (plan_out.get("factual_order") if plan_out else None)
    )
    factual_order_zh = (
        detail_dict.get("factual_order_zh")
        or (plan_out.get("factual_order_zh") if plan_out else None)
    )
    resolution_rule = (
        detail_dict.get("resolution_rule")
        or (plan_out.get("resolution_rule") if plan_out else None)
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
        "entry_zone_low": float(row.entry_zone_low) if row.entry_zone_low is not None else None,
        "entry_zone_high": float(row.entry_zone_high) if row.entry_zone_high is not None else None,
        "trigger_price": float(row.trigger_price) if row.trigger_price is not None else None,
        "source_kind": str(getattr(row, "source_kind", None) or "FORWARD_PAPER"),
        "rule_version": row.rule_version,
        "snapshot_sha256": row.snapshot_sha256,
        "invalidation_condition": row.invalidation_condition,
        "evidence": evidence,
        "published_at_utc": row.published_at_utc,
        "replay_cutoff_utc": row.replay_cutoff_utc,
        "chart_deeplink": chart_deeplink,
        "stock_deeplink": stock_deeplink,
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
        "factual_order": factual_order,
        "factual_order_zh": factual_order_zh,
        "resolution_rule": resolution_rule,
        "hit": row.hit,
        "naive_up_hit": row.naive_up_hit,
        "horizon_outcomes": detail_dict.get("horizon_outcomes"),
        "trading_day_horizons": detail_dict.get("trading_day_horizons"),
        "plan_outcome": plan_out,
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
    entry_zone_low: Optional[float] = None,
    entry_zone_high: Optional[float] = None,
    trigger_price: Optional[float] = None,
    source_kind: str = "FORWARD_PAPER",
    rule_version: str = "chanlun_v45",
    snapshot_sha256: str = "",
    published_at_utc: Optional[str] = None,
    replay_cutoff_utc: Optional[str] = None,
    invalidation_condition: Optional[str] = None,
    evidence: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Create and persist an immutable PENDING directional judgment record."""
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
    norm_source = normalize_source_kind(source_kind)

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

    def _opt_pos(val: Optional[float], code: str, label: str) -> Optional[float]:
        if val is None:
            return None
        try:
            f = float(val)
        except (TypeError, ValueError) as exc:
            raise QuantPilotHttpError(
                status_code=422,
                code=code,
                detail=f"{label} must be a finite positive number when provided.",
            ) from exc
        if not math.isfinite(f) or f <= 0:
            raise QuantPilotHttpError(
                status_code=422,
                code=code,
                detail=f"{label} must be a finite positive number when provided.",
            )
        return round(f, 6)

    stop_px = _opt_pos(stop_price, "INVALID_STOP_PRICE", "stop_price")
    target_px = _opt_pos(target_price, "INVALID_TARGET_PRICE", "target_price")
    ez_low = _opt_pos(entry_zone_low, "INVALID_ENTRY_ZONE", "entry_zone_low")
    ez_high = _opt_pos(entry_zone_high, "INVALID_ENTRY_ZONE", "entry_zone_high")
    trig_px = _opt_pos(trigger_price, "INVALID_TRIGGER_PRICE", "trigger_price")
    if ez_low is not None and ez_high is not None and ez_low > ez_high:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_ENTRY_ZONE",
            detail="entry_zone_low must be <= entry_zone_high.",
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
            stop_price=stop_px,
            target_price=target_px,
            entry_zone_low=ez_low,
            entry_zone_high=ez_high,
            trigger_price=trig_px,
            source_kind=norm_source,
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


def _parse_single_bar_ts(raw: Any) -> Optional[datetime]:
    if raw is None or not str(raw).strip():
        return None
    s = str(raw).strip()
    try:
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            dt = datetime.fromisoformat(f"{s}T23:59:59+00:00")
        else:
            dt = datetime.fromisoformat(s.replace(" ", "T").replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _extract_bar_day_and_ts(bar: Mapping[str, Any]) -> Tuple[Optional[str], Optional[datetime]]:
    raw_end = bar.get("bar_end_utc")
    raw_start = bar.get("bar_start_utc")
    raw_date = bar.get("date") or bar.get("label") or bar.get("time")

    ts_dt: Optional[datetime] = None
    for cand in (raw_end, raw_start, raw_date):
        dt = _parse_single_bar_ts(cand)
        if dt is not None:
            ts_dt = dt
            break

    day_str: Optional[str] = None
    if raw_date is not None and len(str(raw_date).strip()) >= 10:
        cand_day = str(raw_date).strip()[:10]
        if cand_day[4:5] == "-" and cand_day[7:8] == "-":
            day_str = cand_day
    if day_str is None and ts_dt is not None:
        day_str = ts_dt.date().isoformat()
    return day_str, ts_dt


def _extract_bar_start_ts(bar: Mapping[str, Any]) -> Optional[datetime]:
    raw_start = bar.get("bar_start_utc")
    if raw_start is not None and str(raw_start).strip():
        return _parse_single_bar_ts(raw_start)
    return None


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
        start_dt = _extract_bar_start_ts(b)
        if is_intraday:
            # Strictly post-freeze bars only: `bar_start_utc > freeze_time` when available
            ref_dt = start_dt if start_dt is not None else bar_dt
            if ref_dt is None:
                continue
            if ref_dt <= pub_dt:
                continue
            sort_key = (start_dt or bar_dt).isoformat()
        else:
            if start_dt is not None and start_dt <= pub_dt and (day_str is None or day_str <= pub_day):
                continue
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


def _lookup_lower_tf_for_bar(
    lower_tf_bars_by_bar: Optional[Mapping[Any, Sequence[Mapping[str, Any]]]],
    bar: Mapping[str, Any],
    idx_1based: int,
) -> Optional[Sequence[Mapping[str, Any]]]:
    if not lower_tf_bars_by_bar:
        return None
    day_str, _ = _extract_bar_day_and_ts(bar)
    for key in (
        bar.get("label"),
        bar.get("date"),
        bar.get("bar_start_utc"),
        bar.get("time"),
        day_str,
        str(idx_1based),
        idx_1based,
    ):
        if key is not None and key in lower_tf_bars_by_bar:
            return lower_tf_bars_by_bar[key]
    return None


def _pure_direction_outcome(
    direction: str,
    anchor: float,
    bar: Mapping[str, Any],
) -> Dict[str, Any]:
    close_px = float(bar["close"])
    raw_ret_pct = ((close_px - anchor) / anchor) * 100.0
    is_down = direction == "DOWN"
    signed_ret_pct = -raw_ret_pct if is_down else raw_ret_pct
    is_tie = math.isclose(close_px, anchor, rel_tol=0.0, abs_tol=1e-9)
    naive_up_hit = bool(close_px > anchor) and not is_tie

    if direction == "NEUTRAL":
        outcome = "NEUTRAL"
        hit: Optional[bool] = None
    elif is_tie:
        outcome = "TIE"
        hit = False
    elif is_down:
        hit = bool(close_px < anchor)
        outcome = "HIT" if hit else "MISS"
    else:
        hit = bool(close_px > anchor)
        outcome = "HIT" if hit else "MISS"

    day_str, _ = _extract_bar_day_and_ts(bar)
    return {
        "status": "MATURED",
        "bar_date": str(bar.get("date") or bar.get("label") or day_str or ""),
        "close_price": round(close_px, 6),
        "return_pct": round(raw_ret_pct, 4),
        "signed_return_pct": round(signed_ret_pct, 4),
        "outcome": outcome,
        "hit": hit,
        "is_tie": is_tie,
        "naive_up_hit": naive_up_hit,
        "excluded_missing": False,
    }


def _next_trading_sessions(market: str, start_date: date, count: int) -> List[date]:
    out: List[date] = []
    cur = start_date
    for _ in range(count):
        nxt = next_session(market, cur, inclusive=False)
        if nxt is None:
            nxt = cur + timedelta(days=1)
        out.append(nxt)
        cur = nxt
    return out


def _count_missing_sessions_between(market: str, d_prev: date, d_curr: date) -> int:
    if d_curr <= d_prev:
        return 0
    missing = 0
    cur = d_prev
    for _ in range(60):
        nxt = next_session(market, cur, inclusive=False)
        if nxt is None or nxt >= d_curr:
            break
        missing += 1
        cur = nxt
    return missing


def _evaluate_horizon_outcomes(
    row: DirectionScorecardEntry,
    post_bars: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Derive 1/3/5/12-bar pure directional outcomes using expected calendar slots (never shifting across gaps)."""
    anchor = float(row.anchor_price)
    direction = str(row.direction).upper()
    market = str(row.market or "US").upper()
    timeframe = str(row.timeframe or "1d").lower()
    pub_dt, _ = _parse_iso_utc(row.published_at_utc, default_now=False)
    max_h = max(EXTENDED_BAR_HORIZONS)
    outcomes: Dict[str, Any] = {}

    if timeframe == "1d":
        expected_dates = _next_trading_sessions(market, pub_dt.date(), max_h)
        bar_by_day: Dict[str, Mapping[str, Any]] = {}
        for b in post_bars:
            d_str, _ = _extract_bar_day_and_ts(b)
            if d_str:
                bar_by_day[d_str] = b
        latest_day = max(bar_by_day.keys()) if bar_by_day else None

        for h in EXTENDED_BAR_HORIZONS:
            exp_day = expected_dates[h - 1].isoformat()
            if exp_day in bar_by_day:
                res = _pure_direction_outcome(direction, anchor, bar_by_day[exp_day])
                res["horizon_bars"] = h
                res["expected_slot_date"] = exp_day
                outcomes[str(h)] = res
            elif latest_day is not None and latest_day > exp_day:
                outcomes[str(h)] = {
                    "horizon_bars": h,
                    "status": "MISSING_DATA",
                    "expected_slot_date": exp_day,
                    "bar_date": None,
                    "close_price": None,
                    "return_pct": None,
                    "signed_return_pct": None,
                    "outcome": "MISSING_DATA",
                    "hit": None,
                    "is_tie": False,
                    "naive_up_hit": None,
                    "excluded_missing": True,
                }
            else:
                outcomes[str(h)] = {
                    "horizon_bars": h,
                    "status": "PENDING",
                    "expected_slot_date": exp_day,
                    "bar_date": None,
                    "close_price": None,
                    "return_pct": None,
                    "signed_return_pct": None,
                    "outcome": "PENDING",
                    "hit": None,
                    "is_tie": False,
                    "naive_up_hit": None,
                    "excluded_missing": False,
                }
        return outcomes

    if timeframe in ("1h", "4h"):
        step_sec = 3600.0 if timeframe == "1h" else 14400.0
        bars_per_day = 7 if timeframe == "1h" else 2
        tz = ZoneInfo(MARKET_TZ.get(market, "UTC"))
        slots: Dict[int, Mapping[str, Any]] = {}
        prev_slot = 0
        prev_dt: Optional[datetime] = None

        for b in post_bars:
            b_start = _extract_bar_start_ts(b)
            _, b_ts = _extract_bar_day_and_ts(b)
            cur_dt = b_start or b_ts
            if cur_dt is None:
                continue
            if prev_dt is None:
                delta_slots = 1
                if market == "CRYPTO":
                    gap_sec = (cur_dt - pub_dt).total_seconds()
                    if gap_sec > step_sec * 1.1:
                        delta_slots = max(1, int(round(gap_sec / step_sec)))
                else:
                    pub_local_day = pub_dt.astimezone(tz).date()
                    cur_local_day = cur_dt.astimezone(tz).date()
                    if cur_local_day == pub_local_day:
                        gap_sec = (cur_dt - pub_dt).total_seconds()
                        _o, bs, be, _c, _ec, _m = _session_bounds_utc(market, cur_local_day)
                        crosses_lunch = bool(bs and be and pub_dt <= bs and cur_dt >= be)
                        if not crosses_lunch and gap_sec > step_sec * 1.1:
                            delta_slots = max(1, int(round(gap_sec / step_sec)))
                    else:
                        skipped_days = _count_missing_sessions_between(market, pub_local_day, cur_local_day)
                        if skipped_days > 0:
                            delta_slots = 1 + skipped_days * bars_per_day
                slot_idx = delta_slots
            else:
                if market == "CRYPTO":
                    gap_sec = (cur_dt - prev_dt).total_seconds()
                    delta_slots = max(1, int(round(gap_sec / step_sec)))
                else:
                    prev_day = prev_dt.astimezone(tz).date()
                    cur_day = cur_dt.astimezone(tz).date()
                    if cur_day == prev_day:
                        gap_sec = (cur_dt - prev_dt).total_seconds()
                        _o, bs, be, _c, _ec, _m = _session_bounds_utc(market, cur_day)
                        crosses_lunch = bool(bs and be and prev_dt <= bs and cur_dt >= be)
                        if crosses_lunch:
                            delta_slots = 1
                        else:
                            delta_slots = max(1, int(round(gap_sec / step_sec)))
                    else:
                        skipped_days = _count_missing_sessions_between(market, prev_day, cur_day)
                        delta_slots = 1 + skipped_days * bars_per_day
                slot_idx = prev_slot + delta_slots

            slots[slot_idx] = b
            prev_slot = slot_idx
            prev_dt = cur_dt

        max_obs_slot = max(slots.keys()) if slots else 0
        for h in EXTENDED_BAR_HORIZONS:
            if h in slots:
                res = _pure_direction_outcome(direction, anchor, slots[h])
                res["horizon_bars"] = h
                outcomes[str(h)] = res
            elif max_obs_slot > h:
                outcomes[str(h)] = {
                    "horizon_bars": h,
                    "status": "MISSING_DATA",
                    "bar_date": None,
                    "close_price": None,
                    "return_pct": None,
                    "signed_return_pct": None,
                    "outcome": "MISSING_DATA",
                    "hit": None,
                    "is_tie": False,
                    "naive_up_hit": None,
                    "excluded_missing": True,
                }
            else:
                outcomes[str(h)] = {
                    "horizon_bars": h,
                    "status": "PENDING",
                    "bar_date": None,
                    "close_price": None,
                    "return_pct": None,
                    "signed_return_pct": None,
                    "outcome": "PENDING",
                    "hit": None,
                    "is_tie": False,
                    "naive_up_hit": None,
                    "excluded_missing": False,
                }
        return outcomes

    # Weekly / Monthly slot indexing using calendar week/month difference
    pub_d = pub_dt.date()
    slots_wm: Dict[int, Mapping[str, Any]] = {}
    for b in post_bars:
        d_str, _ = _extract_bar_day_and_ts(b)
        if not d_str:
            continue
        try:
            bd = date.fromisoformat(d_str)
        except ValueError:
            continue
        if timeframe == "1wk":
            p_mon = pub_d - timedelta(days=pub_d.weekday())
            b_mon = bd - timedelta(days=bd.weekday())
            diff = (b_mon - p_mon).days // 7
        else:
            diff = (bd.year - pub_d.year) * 12 + (bd.month - pub_d.month)
        if diff >= 1:
            slots_wm[diff] = b

    max_wm = max(slots_wm.keys()) if slots_wm else 0
    for h in EXTENDED_BAR_HORIZONS:
        if h in slots_wm:
            res = _pure_direction_outcome(direction, anchor, slots_wm[h])
            res["horizon_bars"] = h
            outcomes[str(h)] = res
        elif max_wm > h:
            outcomes[str(h)] = {
                "horizon_bars": h,
                "status": "MISSING_DATA",
                "bar_date": None,
                "close_price": None,
                "return_pct": None,
                "signed_return_pct": None,
                "outcome": "MISSING_DATA",
                "hit": None,
                "is_tie": False,
                "naive_up_hit": None,
                "excluded_missing": True,
            }
        else:
            outcomes[str(h)] = {
                "horizon_bars": h,
                "status": "PENDING",
                "bar_date": None,
                "close_price": None,
                "return_pct": None,
                "signed_return_pct": None,
                "outcome": "PENDING",
                "hit": None,
                "is_tie": False,
                "naive_up_hit": None,
                "excluded_missing": False,
            }
    return outcomes


def _evaluate_trading_day_horizons(
    row: DirectionScorecardEntry,
    post_bars: Sequence[Mapping[str, Any]],
    *,
    daily_bars: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Derive 1-5 trading-day calendar-close outcomes (never approximating trading days as intraday bar counts)."""
    anchor = float(row.anchor_price)
    direction = str(row.direction).upper()
    market = str(row.market or "US").upper()
    timeframe = str(row.timeframe or "1d").lower()
    pub_dt, pub_iso = _parse_iso_utc(row.published_at_utc, default_now=False)
    tz = ZoneInfo(MARKET_TZ.get(market, "UTC"))

    if timeframe == "1d" and pub_iso.endswith("T00:00:00Z"):
        pub_anchor_date = pub_dt.date()
    else:
        pub_anchor_date = pub_dt.astimezone(tz).date()

    # If published on a non-trading day, next_session(inclusive=False) lands on the next regular trading day (Day 1).
    # If published on a trading day, next_session(inclusive=False) lands on the 1st trading day AFTER publish day (Day 1).
    expected_td_dates = _next_trading_sessions(market, pub_anchor_date, max(TRADING_DAY_HORIZONS))

    daily_close_by_day: Dict[str, Mapping[str, Any]] = {}
    if daily_bars is not None and len(daily_bars) > 0:
        for b in daily_bars:
            ok, _ = _is_completed_valid_bar(b, market=market, timeframe="1d")
            if not ok:
                continue
            d_str, _ = _extract_bar_day_and_ts(b)
            if d_str and d_str > pub_anchor_date.isoformat():
                daily_close_by_day[d_str] = b
    elif timeframe == "1d":
        for b in post_bars:
            d_str, _ = _extract_bar_day_and_ts(b)
            if d_str and d_str > pub_anchor_date.isoformat():
                daily_close_by_day[d_str] = b
    elif timeframe in ("1h", "4h"):
        # Aggregate closed intraday bars strictly by market-local trading date (never by fixed bar count!)
        grouped: Dict[str, List[Tuple[datetime, Mapping[str, Any]]]] = {}
        for b in post_bars:
            _, b_dt = _extract_bar_day_and_ts(b)
            if b_dt is None:
                continue
            local_d = b_dt.astimezone(tz).date().isoformat()
            if local_d <= pub_anchor_date.isoformat():
                continue
            grouped.setdefault(local_d, []).append((b_dt, b))
        all_days_sorted = sorted(grouped.keys())
        last_day_in_feed = all_days_sorted[-1] if all_days_sorted else None
        for d_str in all_days_sorted:
            day_entries = sorted(grouped[d_str], key=lambda pair: pair[0])
            last_dt, last_bar = day_entries[-1]
            if d_str != last_day_in_feed or market == "CRYPTO":
                daily_close_by_day[d_str] = last_bar
            else:
                sess_close = session_close_utc(market, date.fromisoformat(d_str))
                if sess_close is None or last_dt >= sess_close:
                    daily_close_by_day[d_str] = last_bar

    latest_day = max(daily_close_by_day.keys()) if daily_close_by_day else None
    out: Dict[str, Any] = {}
    for k in TRADING_DAY_HORIZONS:
        target_day = expected_td_dates[k - 1].isoformat()
        if target_day in daily_close_by_day:
            res = _pure_direction_outcome(direction, anchor, daily_close_by_day[target_day])
            res["trading_days"] = k
            res["target_trading_date"] = target_day
            out[str(k)] = res
        elif latest_day is not None and latest_day > target_day:
            out[str(k)] = {
                "trading_days": k,
                "target_trading_date": target_day,
                "status": "MISSING_DATA",
                "bar_date": None,
                "close_price": None,
                "return_pct": None,
                "signed_return_pct": None,
                "outcome": "MISSING_DATA",
                "hit": None,
                "is_tie": False,
                "naive_up_hit": None,
                "excluded_missing": True,
            }
        else:
            out[str(k)] = {
                "trading_days": k,
                "target_trading_date": target_day,
                "status": "PENDING",
                "bar_date": None,
                "close_price": None,
                "return_pct": None,
                "signed_return_pct": None,
                "outcome": "PENDING",
                "hit": None,
                "is_tie": False,
                "naive_up_hit": None,
                "excluded_missing": False,
            }
    return out


def _evaluate_plan_outcome(
    row: DirectionScorecardEntry,
    post_bars: Sequence[Mapping[str, Any]],
    *,
    horizon: int,
    lower_tf_bars_by_bar: Optional[Mapping[Any, Sequence[Mapping[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Evaluate plan trigger status, intrabar stop/target order, and post-trigger net expectancy."""
    direction = str(row.direction).upper()
    anchor = float(row.anchor_price)
    stop_px = float(row.stop_price) if row.stop_price is not None else None
    target_px = float(row.target_price) if row.target_price is not None else None
    ez_low = float(row.entry_zone_low) if getattr(row, "entry_zone_low", None) is not None else None
    ez_high = float(row.entry_zone_high) if getattr(row, "entry_zone_high", None) is not None else None
    trig_px = float(row.trigger_price) if getattr(row, "trigger_price", None) is not None else None
    source_kind = str(getattr(row, "source_kind", None) or "FORWARD_PAPER")

    evidence_dict: Dict[str, Any] = {}
    if row.evidence_json:
        try:
            parsed_ev = json.loads(row.evidence_json)
            if isinstance(parsed_ev, dict):
                evidence_dict = parsed_ev
        except Exception:
            evidence_dict = {}

    if direction == "NEUTRAL":
        return {
            "has_plan": False,
            "status": "NO_PLAN",
            "filled": False,
            "entry_fill_price": None,
            "raw_exit_price": None,
            "exit_outcome": "NONE",
            "factual_order": "NONE",
            "factual_order_zh": "未触发",
            "ambiguous_bar": False,
            "gap_fill": False,
            "resolution_rule": "NEUTRAL_OBSERVATION",
            "lower_tf_evidence_valid": False,
            "lower_tf_reject_reason": None,
            "gross_return_pct": None,
            "round_trip_cost_pct": None,
            "net_return_pct": None,
            "cost_model": "backtest.execution_model",
        }

    is_down = direction == "DOWN"
    side = "SHORT" if is_down else "LONG"
    has_pending_entry = any(v is not None for v in (ez_low, ez_high, trig_px))
    has_plan = has_pending_entry or (stop_px is not None) or (target_px is not None)

    if not has_plan:
        return {
            "has_plan": False,
            "status": "NO_PLAN",
            "filled": False,
            "entry_fill_price": None,
            "raw_exit_price": None,
            "exit_outcome": "NONE",
            "factual_order": "NONE",
            "factual_order_zh": "未触发",
            "ambiguous_bar": False,
            "gap_fill": False,
            "resolution_rule": "NO_PLAN",
            "lower_tf_evidence_valid": False,
            "lower_tf_reject_reason": None,
            "gross_return_pct": None,
            "round_trip_cost_pct": None,
            "net_return_pct": None,
            "cost_model": "backtest.execution_model",
        }

    # Optional real paper/manual fill record supplied in evidence
    actual_entry = evidence_dict.get("actual_entry_price")
    actual_exit = evidence_dict.get("actual_exit_price")
    if (
        source_kind in ("MANUAL_ACTUAL", "FORWARD_PAPER")
        and isinstance(actual_entry, (int, float))
        and isinstance(actual_exit, (int, float))
        and float(actual_entry) > 0
        and float(actual_exit) > 0
    ):
        ae = float(actual_entry)
        ax = float(actual_exit)
        raw_ret = ((ax - ae) / ae) * 100.0
        gross_pct = -raw_ret if is_down else raw_ret
        actual_fee_pct = evidence_dict.get("actual_fee_pct")
        if isinstance(actual_fee_pct, (int, float)) and math.isfinite(float(actual_fee_pct)):
            rt_cost_pct = max(0.0, float(actual_fee_pct))
            cost_model = "actual_fill_record"
        else:
            rt_cost_pct = float(round_trip_cost_ratio(row.symbol, price=ae).get("round_trip_pct") or 0.0) * 100.0
            cost_model = "backtest.execution_model"
        return {
            "has_plan": True,
            "status": "TRIGGERED",
            "filled": True,
            "entry_fill_price": round(ae, 6),
            "raw_exit_price": round(ax, 6),
            "exit_outcome": "ACTUAL_FILL_CLOSED",
            "factual_order": "ACTUAL_FILL",
            "factual_order_zh": "实际成交记录",
            "ambiguous_bar": False,
            "gap_fill": False,
            "resolution_rule": "ACTUAL_FILL_RECORD",
            "lower_tf_evidence_valid": False,
            "lower_tf_reject_reason": None,
            "gross_return_pct": round(gross_pct, 4),
            "round_trip_cost_pct": round(rt_cost_pct, 4),
            "net_return_pct": round(gross_pct - rt_cost_pct, 4),
            "cost_model": cost_model,
        }

    eval_bars = list(post_bars[:horizon])
    if not eval_bars:
        return {
            "has_plan": True,
            "status": "PENDING",
            "filled": False,
            "entry_fill_price": None,
            "raw_exit_price": None,
            "exit_outcome": "NONE",
            "factual_order": "NONE",
            "factual_order_zh": "未触发",
            "ambiguous_bar": False,
            "gap_fill": False,
            "resolution_rule": "PENDING",
            "lower_tf_evidence_valid": False,
            "lower_tf_reject_reason": None,
            "gross_return_pct": None,
            "round_trip_cost_pct": None,
            "net_return_pct": None,
            "cost_model": "backtest.execution_model",
        }

    filled = not has_pending_entry
    entry_fill_price: Optional[float] = anchor if filled else None
    entry_bar_idx: Optional[int] = 0 if filled else None
    plan_status = "TRIGGERED" if filled else "PENDING"

    exit_outcome = "NONE"
    raw_exit_price: Optional[float] = None
    factual_order = "NONE"
    factual_order_zh = "未触发"
    ambiguous_bar = False
    gap_fill = False
    resolution_rule = "NO_TRIGGER"
    lower_tf_evidence_valid = False
    lower_tf_reject_reason: Optional[str] = None
    settled = False

    z_lo = ez_low if ez_low is not None else ez_high
    z_hi = ez_high if ez_high is not None else ez_low

    for idx_b, bar in enumerate(eval_bars, start=1):
        bo = float(bar["open"])
        bh = float(bar["high"])
        bl = float(bar["low"])
        bc = float(bar["close"])
        sub_bars = _lookup_lower_tf_for_bar(lower_tf_bars_by_bar, bar, idx_b)
        p_src = bar.get("source_id") or bar.get("source")
        p_adj = bar.get("adjustment")
        p_exp = bar.get("expected_sub_bar_count")

        entered_this_bar = False
        if not filled:
            if z_lo is not None and z_hi is not None:
                entry_touched = (bl <= z_hi) and (bh >= z_lo)
                cand_fill = min(max(bo, z_lo), z_hi)
            elif trig_px is not None:
                if is_down:
                    if trig_px <= anchor:
                        entry_touched = bl <= trig_px
                        cand_fill = min(bo, trig_px)
                    else:
                        entry_touched = bh >= trig_px
                        cand_fill = max(bo, trig_px)
                else:
                    if trig_px >= anchor:
                        entry_touched = bh >= trig_px
                        cand_fill = max(bo, trig_px)
                    else:
                        entry_touched = bl <= trig_px
                        cand_fill = min(bo, trig_px)
            else:
                entry_touched = False
                cand_fill = anchor

            # Check invalidation BEFORE entry
            stop_before_entry_gap = False
            stop_touched_now = False
            if stop_px is not None:
                if is_down:
                    stop_before_entry_gap = bo >= stop_px
                    stop_touched_now = bh >= stop_px
                else:
                    stop_before_entry_gap = bo <= stop_px
                    stop_touched_now = bl <= stop_px

            if stop_before_entry_gap:
                plan_status = "INVALIDATED_BEFORE_ENTRY"
                resolution_rule = "INVALIDATED_BEFORE_ENTRY"
                break
            if stop_touched_now and not entry_touched:
                plan_status = "INVALIDATED_BEFORE_ENTRY"
                resolution_rule = "INVALIDATED_BEFORE_ENTRY"
                break
            if stop_touched_now and entry_touched and not sub_bars:
                # Same-bar entry + stop without lower-TF evidence -> unconfirmed entry!
                plan_status = "DATA_UNCONFIRMED"
                resolution_rule = "ENTRY_STOP_SAME_BAR_UNCONFIRMED"
                factual_order = "UNKNOWN"
                factual_order_zh = "先后不明"
                ambiguous_bar = True
                break

            if entry_touched:
                filled = True
                entered_this_bar = True
                plan_status = "TRIGGERED"
                entry_fill_price = round(float(cand_fill), 6)
                entry_bar_idx = idx_b
            else:
                continue

        eval_open = float(entry_fill_price) if (entered_this_bar and entry_fill_price is not None) else bo
        res = resolve_intrabar_stop_and_target(
            open_price=eval_open,
            high_price=bh,
            low_price=bl,
            close_price=bc,
            stop_price=stop_px,
            target_price=target_px,
            side=side,
            lower_tf_bars=sub_bars,
            parent_symbol=row.symbol if sub_bars else None,
            parent_source_id=str(p_src) if (sub_bars and p_src) else None,
            parent_adjustment=str(p_adj) if (sub_bars and p_adj) else None,
            expected_sub_bar_count=int(p_exp) if (sub_bars and p_exp is not None) else None,
            parent_open=bo if sub_bars else None,
            parent_high=bh if sub_bars else None,
            parent_low=bl if sub_bars else None,
            parent_close=bc if sub_bars else None,
            parent_start_utc=bar.get("bar_start_utc") if sub_bars else None,
            parent_end_utc=bar.get("bar_end_utc") if sub_bars else None,
        )
        if res["outcome"] != "NONE":
            exit_outcome = str(res["outcome"])
            raw_exit_price = float(res["raw_fill_price"]) if res["raw_fill_price"] is not None else None
            factual_order = str(res["factual_order"])
            factual_order_zh = str(res["factual_order_zh"])
            ambiguous_bar = bool(res["ambiguous_bar"])
            gap_fill = bool(res["gap_fill"])
            resolution_rule = str(res["resolution_rule"])
            lower_tf_evidence_valid = bool(res["lower_tf_evidence_valid"])
            lower_tf_reject_reason = res.get("lower_tf_reject_reason")
            settled = True
            break

    if not filled:
        if plan_status == "PENDING" and len(post_bars) >= horizon:
            plan_status = "EXPIRED_UNFILLED"
            resolution_rule = "EXPIRED_UNFILLED"
        # A05 invariant: unfilled plans NEVER receive fake fill price or PnL!
        return {
            "has_plan": True,
            "status": plan_status,
            "filled": False,
            "entry_bar_index": None,
            "entry_fill_price": None,
            "raw_exit_price": None,
            "exit_outcome": "NONE",
            "factual_order": factual_order,
            "factual_order_zh": factual_order_zh,
            "ambiguous_bar": ambiguous_bar,
            "gap_fill": False,
            "resolution_rule": resolution_rule,
            "lower_tf_evidence_valid": False,
            "lower_tf_reject_reason": lower_tf_reject_reason,
            "gross_return_pct": None,
            "round_trip_cost_pct": None,
            "net_return_pct": None,
            "settled": False,
            "cost_model": "backtest.execution_model",
        }

    assert entry_fill_price is not None and entry_fill_price > 0
    if not settled and len(post_bars) >= horizon:
        raw_exit_price = float(eval_bars[-1]["close"])
        exit_outcome = "HORIZON_CLOSE"
        resolution_rule = "HORIZON_CLOSE"
        settled = True

    gross_return_pct: Optional[float] = None
    round_trip_cost_pct: Optional[float] = None
    net_return_pct: Optional[float] = None
    if settled and raw_exit_price is not None:
        raw_ret = ((raw_exit_price - entry_fill_price) / entry_fill_price) * 100.0
        signed_gross = -raw_ret if is_down else raw_ret
        rt_cost = float(round_trip_cost_ratio(row.symbol, price=entry_fill_price).get("round_trip_pct") or 0.0) * 100.0
        gross_return_pct = round(signed_gross, 4)
        round_trip_cost_pct = round(rt_cost, 4)
        net_return_pct = round(signed_gross - rt_cost, 4)

    return {
        "has_plan": True,
        "status": "TRIGGERED",
        "filled": True,
        "entry_bar_index": entry_bar_idx,
        "entry_fill_price": round(entry_fill_price, 6),
        "raw_exit_price": round(raw_exit_price, 6) if raw_exit_price is not None else None,
        "exit_outcome": exit_outcome,
        "factual_order": factual_order,
        "factual_order_zh": factual_order_zh,
        "ambiguous_bar": ambiguous_bar,
        "gap_fill": gap_fill,
        "resolution_rule": resolution_rule,
        "lower_tf_evidence_valid": lower_tf_evidence_valid,
        "lower_tf_reject_reason": lower_tf_reject_reason,
        "gross_return_pct": gross_return_pct,
        "round_trip_cost_pct": round_trip_cost_pct,
        "net_return_pct": net_return_pct,
        "settled": settled,
        "cost_model": "backtest.execution_model",
    }


def _evaluate_12_bar_window(
    row: DirectionScorecardEntry,
    window: Sequence[Mapping[str, Any]],
    *,
    lower_tf_bars_by_bar: Optional[Mapping[Any, Sequence[Mapping[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Compute exact legacy 12-bar scorecard metrics using conservative stop-first dual-touch resolution."""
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
                "factual_order": "NONE",
                "factual_order_zh": "未触发",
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
    factual_order = "NONE"
    factual_order_zh = "未触发"

    for idx_b, bar in enumerate(window):
        sub_bars = _lookup_lower_tf_for_bar(lower_tf_bars_by_bar, bar, idx_b + 1)
        p_src = bar.get("source_id") or bar.get("source")
        p_adj = bar.get("adjustment")
        p_exp = bar.get("expected_sub_bar_count")
        res = resolve_intrabar_stop_and_target(
            open_price=float(bar["open"]),
            high_price=float(bar["high"]),
            low_price=float(bar["low"]),
            close_price=float(bar["close"]),
            stop_price=stop_px,
            target_price=target_px,
            side=side,
            lower_tf_bars=sub_bars,
            parent_symbol=row.symbol if sub_bars else None,
            parent_source_id=str(p_src) if (sub_bars and p_src) else None,
            parent_adjustment=str(p_adj) if (sub_bars and p_adj) else None,
            expected_sub_bar_count=int(p_exp) if (sub_bars and p_exp is not None) else None,
            parent_open=float(bar["open"]) if sub_bars else None,
            parent_high=float(bar["high"]) if sub_bars else None,
            parent_low=float(bar["low"]) if sub_bars else None,
            parent_close=float(bar["close"]) if sub_bars else None,
            parent_start_utc=bar.get("bar_start_utc") if sub_bars else None,
            parent_end_utc=bar.get("bar_end_utc") if sub_bars else None,
        )
        if res["outcome"] != "NONE":
            touch_bar_index = idx_b
            resolution_rule = str(res["resolution_rule"])
            factual_order = str(res["factual_order"])
            factual_order_zh = str(res["factual_order_zh"])
            if res["ambiguous_bar"]:
                first_touch = "AMBIGUOUS_CONSERVATIVE"
                ambiguous_touch = True
            elif res["outcome"] == "STOP_FIRST":
                first_touch = "SL"
            elif res["outcome"] in ("TARGET_FIRST", "TARGET_HIT", "PARTIAL_TARGET"):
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
            "factual_order": factual_order,
            "factual_order_zh": factual_order_zh,
        },
    }


def evaluate_direction_scorecard(
    *,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
    judgment_id: Optional[str] = None,
    bars_override: Optional[Sequence[Mapping[str, Any]]] = None,
    daily_bars_override: Optional[Sequence[Mapping[str, Any]]] = None,
    lower_tf_bars_by_bar: Optional[Mapping[Any, Sequence[Mapping[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Evaluate pending scorecard judgments across legacy 12-bar, 1/3/5/12-bar pure direction, 1-5 trading days & plans.

    Strictly idempotent: re-running on the same dataset never inflates sample counts or mutates frozen publish-time fields.
    """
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

            daily_series: Optional[List[Dict[str, Any]]] = None
            if daily_bars_override is not None:
                daily_series = [dict(b) for b in daily_bars_override]
            elif row.timeframe in ("1h", "4h") and bars_override is None:
                d_key = (row.symbol, "1d")
                if d_key not in bars_cache:
                    bars_cache[d_key] = _fetch_bars_for_scorecard(row.symbol, "1d")
                daily_series = bars_cache[d_key]

            post_bars, skipped_non_trading = _select_post_publish_completed_bars(
                series,
                published_at_utc=row.published_at_utc,
                market=row.market,
                timeframe=row.timeframe,
            )
            horizon = max(1, int(row.eval_horizon_bars or EVAL_HORIZON_BARS))
            row.completed_bars_count = min(horizon, len(post_bars))
            row.evaluated_at_utc = now_iso

            horizon_outcomes = _evaluate_horizon_outcomes(row, post_bars)
            trading_day_horizons = _evaluate_trading_day_horizons(
                row,
                post_bars,
                daily_bars=daily_series,
            )
            plan_outcome = _evaluate_plan_outcome(
                row,
                post_bars,
                horizon=horizon,
                lower_tf_bars_by_bar=lower_tf_bars_by_bar,
            )

            if len(post_bars) >= horizon:
                outcome = _evaluate_12_bar_window(
                    row,
                    post_bars[:horizon],
                    lower_tf_bars_by_bar=lower_tf_bars_by_bar,
                )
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
                    "horizon_outcomes": horizon_outcomes,
                    "trading_day_horizons": trading_day_horizons,
                    "plan_outcome": plan_outcome,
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
                row.ambiguous_touch = bool(plan_outcome.get("ambiguous_bar"))
                row.eval_detail_json = json.dumps(
                    {
                        "horizon_bars": horizon,
                        "completed_post_publish_bars": len(post_bars),
                        "bars_remaining": max(0, horizon - len(post_bars)),
                        "skipped_non_trading_bars": skipped_non_trading,
                        "calendar_mode": cal_mode,
                        "factual_order": plan_outcome.get("factual_order"),
                        "factual_order_zh": plan_outcome.get("factual_order_zh"),
                        "resolution_rule": plan_outcome.get("resolution_rule"),
                        "horizon_outcomes": horizon_outcomes,
                        "trading_day_horizons": trading_day_horizons,
                        "plan_outcome": plan_outcome,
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


def _parse_row_detail(row: DirectionScorecardEntry) -> Dict[str, Any]:
    if not row.eval_detail_json:
        return {}
    try:
        parsed = json.loads(row.eval_detail_json)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _aggregate_directional_buckets(
    rows: Sequence[DirectionScorecardEntry],
    *,
    detail_field: str,
    keys: Sequence[int],
    key_label: str,
) -> Dict[str, Any]:
    stats_out: Dict[str, Any] = {}
    for k in keys:
        k_str = str(k)
        total_seen = 0
        matured_total = 0
        dir_matured = 0
        hit_cnt = 0
        miss_cnt = 0
        tie_cnt = 0
        neutral_cnt = 0
        pending_cnt = 0
        missing_cnt = 0
        naive_up_cnt = 0
        signed_rets: List[float] = []
        raw_rets: List[float] = []

        for r in rows:
            detail = _parse_row_detail(r)
            bucket_map = detail.get(detail_field)
            if not isinstance(bucket_map, dict) or k_str not in bucket_map:
                # Fallback for legacy 12-bar rows evaluated prior to extended scorecard
                if detail_field == "horizon_outcomes" and k == EVAL_HORIZON_BARS:
                    total_seen += 1
                    if r.eval_status == "MATURED":
                        matured_total += 1
                        if r.direction == "NEUTRAL":
                            neutral_cnt += 1
                        else:
                            dir_matured += 1
                            is_tie = (
                                r.eval_close_price is not None
                                and math.isclose(float(r.eval_close_price), float(r.anchor_price), abs_tol=1e-9)
                            )
                            if is_tie:
                                tie_cnt += 1
                            elif (r.direction == "UP" and r.eval_close_price is not None and float(r.eval_close_price) > float(r.anchor_price)) or (
                                r.direction == "DOWN" and r.eval_close_price is not None and float(r.eval_close_price) < float(r.anchor_price)
                            ):
                                hit_cnt += 1
                            else:
                                miss_cnt += 1
                            if r.naive_up_hit is True:
                                naive_up_cnt += 1
                            if r.signed_return_pct is not None:
                                signed_rets.append(float(r.signed_return_pct))
                            if r.return_pct is not None:
                                raw_rets.append(float(r.return_pct))
                    else:
                        pending_cnt += 1
                continue

            entry = bucket_map[k_str]
            if not isinstance(entry, dict):
                continue
            total_seen += 1
            st = str(entry.get("status") or "PENDING").upper()
            if st == "MISSING_DATA":
                missing_cnt += 1
                continue
            if st != "MATURED":
                pending_cnt += 1
                continue

            matured_total += 1
            out_code = str(entry.get("outcome") or "").upper()
            if r.direction == "NEUTRAL" or out_code == "NEUTRAL":
                neutral_cnt += 1
                continue

            dir_matured += 1
            if entry.get("is_tie") or out_code == "TIE":
                tie_cnt += 1
            elif entry.get("hit") is True or out_code == "HIT":
                hit_cnt += 1
            else:
                miss_cnt += 1

            if entry.get("naive_up_hit") is True:
                naive_up_cnt += 1
            if isinstance(entry.get("signed_return_pct"), (int, float)):
                signed_rets.append(float(entry["signed_return_pct"]))
            if isinstance(entry.get("return_pct"), (int, float)):
                raw_rets.append(float(entry["return_pct"]))

        stats_out[k_str] = {
            key_label: k,
            "total_count": total_seen,
            "matured_count": matured_total,
            "directional_matured_count": dir_matured,
            "hit_count": hit_cnt,
            "miss_count": miss_cnt,
            "tie_count": tie_cnt,
            "neutral_count": neutral_cnt,
            "pending_count": pending_cnt,
            "excluded_missing_count": missing_cnt,
            "hit_rate": round(hit_cnt / dir_matured, 4) if dir_matured > 0 else None,
            "naive_always_up_hit_rate": round(naive_up_cnt / dir_matured, 4) if dir_matured > 0 else None,
            "mean_signed_return_pct": round(statistics.mean(signed_rets), 4) if signed_rets else None,
            "buy_and_hold_mean_return_pct": round(statistics.mean(raw_rets), 4) if raw_rets else None,
        }
    return stats_out


def _build_scorecard_summary(rows: Sequence[DirectionScorecardEntry]) -> Dict[str, Any]:
    total = len(rows)
    status_counts = {st: 0 for st in ("PENDING", "MATURED", "INSUFFICIENT_DATA", "NON_TRADING", "INVALIDATED")}
    source_kind_breakdown: Dict[str, int] = {}
    for r in rows:
        st = str(r.eval_status or "PENDING")
        status_counts[st] = status_counts.get(st, 0) + 1
        sk = str(getattr(r, "source_kind", None) or "FORWARD_PAPER")
        source_kind_breakdown[sk] = source_kind_breakdown.get(sk, 0) + 1

    neutral_rows = [r for r in rows if r.direction == "NEUTRAL"]
    matured_rows = [r for r in rows if r.eval_status == "MATURED"]
    dir_matured = [r for r in matured_rows if r.direction in ("UP", "DOWN")]

    # Legacy 12-bar hit & hit_rate semantics — 100% preserved!
    hit_count = sum(1 for r in dir_matured if r.hit is True)
    miss_count = len(dir_matured) - hit_count
    hit_rate: Optional[float] = round(hit_count / len(dir_matured), 4) if dir_matured else None

    naive_hits = sum(1 for r in dir_matured if r.naive_up_hit is True)
    naive_always_up_hit_rate: Optional[float] = (
        round(naive_hits / len(dir_matured), 4) if dir_matured else None
    )

    signed_rets = [float(r.signed_return_pct) for r in dir_matured if r.signed_return_pct is not None]
    raw_rets_12 = [float(r.return_pct) for r in dir_matured if r.return_pct is not None]
    mfes = [float(r.mfe) for r in dir_matured if r.mfe is not None]
    maes = [float(r.mae) for r in dir_matured if r.mae is not None]

    tp_first_count = sum(1 for r in dir_matured if r.first_touch == "TP")
    sl_first_count = sum(1 for r in dir_matured if r.first_touch in ("SL", "AMBIGUOUS_CONSERVATIVE"))
    ambiguous_touch_count = sum(1 for r in matured_rows if bool(r.ambiguous_touch))

    # Extended 1/3/5/12-bar pure directional accuracy & 1-5 trading-day calendar-close outcomes
    horizon_direction_stats = _aggregate_directional_buckets(
        rows,
        detail_field="horizon_outcomes",
        keys=EXTENDED_BAR_HORIZONS,
        key_label="horizon_bars",
    )
    trading_day_stats = _aggregate_directional_buckets(
        rows,
        detail_field="trading_day_horizons",
        keys=TRADING_DAY_HORIZONS,
        key_label="trading_days",
    )

    # Plan trigger rate & post-trigger net expectancy (unfilled plans NEVER get fake PnL)
    plans_total = 0
    triggered_cnt = 0
    inv_before_entry_cnt = 0
    expired_unfilled_cnt = 0
    data_unconfirmed_cnt = 0
    plan_pending_cnt = 0
    ambiguous_order_cnt = 0
    disambiguated_ltf_cnt = 0
    gross_list: List[float] = []
    net_list: List[float] = []
    cost_list: List[float] = []

    for r in rows:
        detail = _parse_row_detail(r)
        po = detail.get("plan_outcome")
        if not isinstance(po, dict) or not po.get("has_plan"):
            continue
        plans_total += 1
        pst = str(po.get("status") or "PENDING").upper()
        if pst == "TRIGGERED":
            triggered_cnt += 1
            if po.get("ambiguous_bar") or po.get("factual_order") == "UNKNOWN":
                ambiguous_order_cnt += 1
            if po.get("resolution_rule") == "DISAMBIGUATED_BY_LOWER_TF":
                disambiguated_ltf_cnt += 1
            if po.get("settled") and isinstance(po.get("net_return_pct"), (int, float)):
                net_list.append(float(po["net_return_pct"]))
                if isinstance(po.get("gross_return_pct"), (int, float)):
                    gross_list.append(float(po["gross_return_pct"]))
                if isinstance(po.get("round_trip_cost_pct"), (int, float)):
                    cost_list.append(float(po["round_trip_cost_pct"]))
        elif pst == "INVALIDATED_BEFORE_ENTRY":
            inv_before_entry_cnt += 1
        elif pst == "EXPIRED_UNFILLED":
            expired_unfilled_cnt += 1
        elif pst == "DATA_UNCONFIRMED":
            data_unconfirmed_cnt += 1
            ambiguous_order_cnt += 1
        else:
            plan_pending_cnt += 1

    decided_plans = triggered_cnt + inv_before_entry_cnt + expired_unfilled_cnt + data_unconfirmed_cnt
    plan_execution_stats = {
        "plans_total": plans_total,
        "triggered_count": triggered_cnt,
        "invalidated_before_entry_count": inv_before_entry_cnt,
        "expired_unfilled_count": expired_unfilled_cnt,
        "data_unconfirmed_count": data_unconfirmed_cnt,
        "pending_count": plan_pending_cnt,
        "trigger_rate": round(triggered_cnt / decided_plans, 4) if decided_plans > 0 else None,
        "settled_triggered_count": len(net_list),
        "post_trigger_gross_expectancy_pct": round(statistics.mean(gross_list), 4) if gross_list else None,
        "post_trigger_net_expectancy_pct": round(statistics.mean(net_list), 4) if net_list else None,
        "avg_round_trip_cost_pct": round(statistics.mean(cost_list), 4) if cost_list else None,
        "ambiguous_order_count": ambiguous_order_cnt,
        "disambiguated_lower_tf_count": disambiguated_ltf_cnt,
        "cost_model": "backtest.execution_model",
    }

    # Multi-timeframe comparison breakdown
    by_tf_groups: Dict[str, List[DirectionScorecardEntry]] = {}
    for r in rows:
        tf_k = str(r.timeframe or "1d")
        by_tf_groups.setdefault(tf_k, []).append(r)

    by_timeframe: Dict[str, Any] = {}
    for tf_k, tf_rows in sorted(by_tf_groups.items()):
        tf_dir_matured = [r for r in tf_rows if r.eval_status == "MATURED" and r.direction in ("UP", "DOWN")]
        tf_hits = sum(1 for r in tf_dir_matured if r.hit is True)
        tf_signed = [float(r.signed_return_pct) for r in tf_dir_matured if r.signed_return_pct is not None]
        tf_raw = [float(r.return_pct) for r in tf_dir_matured if r.return_pct is not None]
        by_timeframe[tf_k] = {
            "timeframe": tf_k,
            "total_count": len(tf_rows),
            "directional_matured_count": len(tf_dir_matured),
            "hit_rate": round(tf_hits / len(tf_dir_matured), 4) if tf_dir_matured else None,
            "mean_signed_return_pct": round(statistics.mean(tf_signed), 4) if tf_signed else None,
            "buy_and_hold_mean_return_pct": round(statistics.mean(tf_raw), 4) if tf_raw else None,
            "horizon_direction_stats": _aggregate_directional_buckets(
                tf_rows,
                detail_field="horizon_outcomes",
                keys=EXTENDED_BAR_HORIZONS,
                key_label="horizon_bars",
            ),
        }

    buy_and_hold_mean_12 = round(statistics.mean(raw_rets_12), 4) if raw_rets_12 else None
    benchmarks = {
        "always_bullish": {
            "strategy": "ALWAYS_UP_12_BAR",
            "hit_rate": naive_always_up_hit_rate,
            "sample_count": len(dir_matured),
            "by_horizon": {
                k: v.get("naive_always_up_hit_rate") for k, v in horizon_direction_stats.items()
            },
        },
        "buy_and_hold": {
            "strategy": "BUY_AND_HOLD_RAW_RETURN",
            "mean_return_pct": buy_and_hold_mean_12,
            "sample_count": len(raw_rets_12),
            "by_horizon_mean_return_pct": {
                k: v.get("buy_and_hold_mean_return_pct") for k, v in horizon_direction_stats.items()
            },
        },
    }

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
        "horizon_direction_stats": horizon_direction_stats,
        "trading_day_stats": trading_day_stats,
        "plan_execution_stats": plan_execution_stats,
        "by_timeframe": by_timeframe,
        "benchmarks": benchmarks,
        "source_kind_breakdown": source_kind_breakdown,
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
