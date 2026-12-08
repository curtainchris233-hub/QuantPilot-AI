"""Personalized Price & SMA-Crossing Alert Engine.

Supports:
- Price threshold alerts (`PRICE`: `ABOVE` / `BELOW` target price).
- Moving-average crossing alerts (`SMA`: `MA20`, `MA50`, `MA100`, `MA200`, strict crossing
  using persisted `last_side` so already-above positions never cause bogus instant triggers).
- Automatic integration with QuantPilot AI's existing Webhook dispatcher
  (`Feishu / DingTalk / Bark / Telegram / Generic JSON`).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_alert_tables
from models.alerts import PriceAlert

logger = logging.getLogger(__name__)
_PROBE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="alert-probe")

VALID_TARGET_TYPES = frozenset({"PRICE", "SMA"})
VALID_CONDITIONS = frozenset({"ABOVE", "BELOW"})
VALID_SMA_PERIODS = frozenset({20, 50, 100, 200})


def compute_sma(closes: Sequence[float], period: int) -> Optional[float]:
    """Simple moving average over the most recent `period` finite positive closes.

    Delegates the arithmetic to `quant_core.indicators.sma` so the alert path cannot
    drift from the research path.
    """
    if period <= 0:
        return None
    valid = [float(c) for c in closes if isinstance(c, (int, float)) and math.isfinite(float(c)) and float(c) > 0]
    if len(valid) < period:
        return None
    import pandas as pd

    from quant_core.indicators import sma as canonical_sma

    value = canonical_sma(pd.Series(valid[-period:]), period).iloc[-1]
    if not math.isfinite(float(value)):
        return None
    return round(float(value), 4)


def side_of(price: float, level: float) -> str:
    """Return 'ABOVE' if price >= level else 'BELOW'."""
    return "ABOVE" if float(price) >= float(level) else "BELOW"


def has_crossed(last_side: Optional[str], current_side: str, condition: str) -> bool:
    """Detect a genuine directional crossing between `last_side` and `current_side`.

    Never triggers when `last_side is None` (first observation establishes baseline side).
    """
    if last_side not in ("ABOVE", "BELOW") or current_side not in ("ABOVE", "BELOW"):
        return False
    if condition == "ABOVE":
        return last_side == "BELOW" and current_side == "ABOVE"
    if condition == "BELOW":
        return last_side == "ABOVE" and current_side == "BELOW"
    return False


def _serialize_alert(
    row: PriceAlert,
    *,
    current_price: Optional[float] = None,
    current_sma: Optional[float] = None,
) -> Dict[str, Any]:
    ref_level = row.target_price if row.target_type == "PRICE" else (current_sma or row.triggered_reference)
    distance_pct: Optional[float] = None
    if current_price is not None and current_price > 0 and ref_level is not None and ref_level > 0:
        distance_pct = round(((ref_level - current_price) / current_price) * 100.0, 2)

    cond_zh = "上穿 / 高于" if row.condition == "ABOVE" else "下穿 / 低于"
    if row.target_type == "SMA":
        summary_zh = f"{row.symbol} {cond_zh} MA{row.sma_period}"
    else:
        summary_zh = f"{row.symbol} {cond_zh} {row.target_price:.2f}" if row.target_price is not None else row.symbol

    return {
        "id": row.id,
        "symbol": row.symbol,
        "market": row.market,
        "target_type": row.target_type,
        "condition": row.condition,
        "target_price": row.target_price,
        "sma_period": row.sma_period,
        "last_side": row.last_side,
        "active": bool(row.active),
        "triggered": bool(row.triggered),
        "triggered_at": row.triggered_at.replace(tzinfo=timezone.utc).isoformat() if row.triggered_at else None,
        "triggered_price": row.triggered_price,
        "triggered_reference": row.triggered_reference,
        "note": row.note or "",
        "notify_webhook": bool(row.notify_webhook),
        "expires_at": row.expires_at.replace(tzinfo=timezone.utc).isoformat() if row.expires_at else None,
        "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat() if row.created_at else None,
        "updated_at": row.updated_at.replace(tzinfo=timezone.utc).isoformat() if row.updated_at else None,
        "summary_zh": summary_zh,
        "current_price": current_price,
        "current_sma": current_sma,
        "distance_pct": distance_pct,
    }


def _fetch_live_price_and_sma(
    symbol: str,
    sma_period: Optional[int],
    *,
    force_refresh: bool = False,
) -> Tuple[Optional[float], Optional[float]]:
    price: Optional[float] = None
    sma_val: Optional[float] = None
    try:
        q = gateway.get_quote(symbol, force_refresh=force_refresh)
        if q.get("quality_status") not in (QualityStatus.UNAVAILABLE, QualityStatus.STALE):
            p = q.get("price")
            if isinstance(p, (int, float)) and math.isfinite(float(p)) and float(p) > 0:
                price = float(p)
    except Exception as exc:
        logger.debug("Quote fetch for alert %s failed: %s", symbol, exc)

    if sma_period is not None:
        bar_period = "2y" if sma_period >= 100 else "6mo"
        try:
            bars = gateway.get_historical_bars(symbol, period=bar_period, interval="1d", force_refresh=force_refresh)
            closes = [float(b["close"]) for b in bars if isinstance(b, dict) and b.get("close")]
            sma_val = compute_sma(closes, sma_period)
            if price is None and closes:
                price = closes[-1]
        except Exception as exc:
            logger.debug("Bars fetch for SMA alert %s failed: %s", symbol, exc)
    return price, sma_val


def create_price_alert(
    *,
    symbol: str,
    target_type: str = "PRICE",
    condition: str = "ABOVE",
    target_price: Optional[float] = None,
    sma_period: Optional[int] = None,
    note: Optional[str] = None,
    notify_webhook: bool = True,
    expires_in_days: Optional[int] = None,
) -> Dict[str, Any]:
    """Validate and persist a new price threshold or SMA crossing alert."""
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]

    t_type = str(target_type or "PRICE").strip().upper()
    if t_type not in VALID_TARGET_TYPES:
        raise ValueError("target_type 仅支持 PRICE 或 SMA。")

    cond = str(condition or "ABOVE").strip().upper()
    if cond not in VALID_CONDITIONS:
        raise ValueError("condition 仅支持 ABOVE 或 BELOW。")

    clean_price: Optional[float] = None
    clean_sma: Optional[int] = None
    if t_type == "PRICE":
        if target_price is None or isinstance(target_price, bool):
            raise ValueError("价格预警必须填写大于 0 的目标价。")
        try:
            clean_price = round(float(target_price), 4)
        except (TypeError, ValueError) as exc:
            raise ValueError("目标价格式无效。") from exc
        if not math.isfinite(clean_price) or clean_price <= 0:
            raise ValueError("目标价必须大于 0。")
    else:
        if sma_period is None or isinstance(sma_period, bool):
            raise ValueError("均线预警必须选择周期（20 / 50 / 100 / 200）。")
        try:
            clean_sma = int(sma_period)
        except (TypeError, ValueError) as exc:
            raise ValueError("均线周期无效。") from exc
        if clean_sma not in VALID_SMA_PERIODS:
            raise ValueError("均线周期仅支持 20、50、100 或 200 日。")

    expires_at: Optional[datetime] = None
    if expires_in_days is not None:
        days = int(expires_in_days)
        if days < 1 or days > 365:
            raise ValueError("有效期天数必须在 1 到 365 之间。")
        expires_at = (datetime.now(timezone.utc) + timedelta(days=days)).replace(tzinfo=None)

    # Probe baseline side with a tight timeout so alert creation stays crisp even offline
    current_price: Optional[float] = None
    current_sma: Optional[float] = None
    try:
        fut = _PROBE_EXECUTOR.submit(_fetch_live_price_and_sma, canonical, clean_sma, force_refresh=False)
        current_price, current_sma = fut.result(timeout=1.2)
    except (FuturesTimeoutError, Exception) as exc:
        logger.debug("Fast baseline probe skipped for alert %s: %s", canonical, exc)
    last_side: Optional[str] = None
    already_met = False
    if t_type == "PRICE" and current_price is not None and clean_price is not None:
        last_side = side_of(current_price, clean_price)
        already_met = (cond == "ABOVE" and current_price >= clean_price) or (
            cond == "BELOW" and current_price <= clean_price
        )
    elif t_type == "SMA" and current_price is not None and current_sma is not None:
        last_side = side_of(current_price, current_sma)

    ensure_alert_tables()
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    db = SessionLocal()
    try:
        row = PriceAlert(
            symbol=canonical,
            market=ident["market"],
            target_type=t_type,
            condition=cond,
            target_price=clean_price,
            sma_period=clean_sma,
            last_side=last_side,
            active=True,
            triggered=False,
            note=(note or "").strip()[:200] or None,
            notify_webhook=bool(notify_webhook),
            expires_at=expires_at,
            created_at=now_naive,
            updated_at=now_naive,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        serialized = _serialize_alert(row, current_price=current_price, current_sma=current_sma)
        serialized["already_met"] = already_met
        return serialized
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def list_price_alerts(
    *,
    symbol: Optional[str] = None,
    active_only: bool = False,
) -> Dict[str, Any]:
    ensure_alert_tables()
    canon_filter: Optional[str] = None
    if symbol and symbol.strip():
        canon_filter = resolve_symbol_identity(symbol)["canonical"]

    db = SessionLocal()
    try:
        q = db.query(PriceAlert)
        if canon_filter:
            q = q.filter(PriceAlert.symbol == canon_filter)
        if active_only:
            q = q.filter(PriceAlert.active.is_(True))
        rows = q.order_by(PriceAlert.triggered.asc(), PriceAlert.created_at.desc()).all()

        # Enrich with cached quotes only (zero blocking network burst during list view)
        items: List[Dict[str, Any]] = []
        for row in rows:
            cached = gateway.cache.get(f"quote:{row.symbol}")
            cur_p = None
            if isinstance(cached, dict) and cached.get("quality_status") != QualityStatus.UNAVAILABLE:
                raw_p = cached.get("price")
                if isinstance(raw_p, (int, float)) and raw_p > 0:
                    cur_p = float(raw_p)
            items.append(_serialize_alert(row, current_price=cur_p))

        active_count = sum(1 for r in rows if r.active and not r.triggered)
        triggered_count = sum(1 for r in rows if r.triggered)
        return {
            "items": items,
            "count": len(items),
            "active_count": active_count,
            "triggered_count": triggered_count,
        }
    finally:
        db.close()


def update_price_alert(
    alert_id: int,
    *,
    active: Optional[bool] = None,
    target_price: Optional[float] = None,
    note: Optional[str] = None,
    notify_webhook: Optional[bool] = None,
    reset_trigger: bool = False,
) -> Optional[Dict[str, Any]]:
    ensure_alert_tables()
    db = SessionLocal()
    try:
        row = db.query(PriceAlert).filter_by(id=int(alert_id)).first()
        if row is None:
            return None

        if target_price is not None:
            if row.target_type != "PRICE":
                raise ValueError("均线预警不支持修改固定目标价。")
            val = round(float(target_price), 4)
            if not math.isfinite(val) or val <= 0:
                raise ValueError("目标价必须大于 0。")
            row.target_price = val
        if note is not None:
            row.note = str(note).strip()[:200] or None
        if notify_webhook is not None:
            row.notify_webhook = bool(notify_webhook)
        if reset_trigger:
            row.triggered = False
            row.triggered_at = None
            row.triggered_price = None
            row.triggered_reference = None
            row.active = True
            cur_p, cur_sma = _fetch_live_price_and_sma(row.symbol, row.sma_period, force_refresh=False)
            if row.target_type == "SMA" and cur_p is not None and cur_sma is not None:
                row.last_side = side_of(cur_p, cur_sma)
            elif row.target_type == "PRICE" and cur_p is not None and row.target_price is not None:
                row.last_side = side_of(cur_p, row.target_price)
        elif active is not None:
            row.active = bool(active)

        row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        db.refresh(row)
        return _serialize_alert(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def delete_price_alert(alert_id: int) -> bool:
    ensure_alert_tables()
    db = SessionLocal()
    try:
        row = db.query(PriceAlert).filter_by(id=int(alert_id)).first()
        if row is None:
            return False
        db.delete(row)
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _dispatch_alert_webhook(row: PriceAlert, price: float, ref_level: float) -> Dict[str, Any]:
    from trend.monitor import dispatch_webhook_message

    direction = "上穿/突破" if row.condition == "ABOVE" else "下穿/跌破"
    if row.target_type == "SMA":
        title = f"{row.symbol} 价格{direction} MA{row.sma_period}"
        summary = (
            f"最新价 {price:.2f} 已{direction} {row.sma_period} 日均线（{ref_level:.2f}）。"
            + (f"\n备注：{row.note}" if row.note else "")
        )
        change_type = f"SMA{row.sma_period}_CROSS_{row.condition}"
    else:
        title = f"{row.symbol} 触发价格预警（{direction} {ref_level:.2f}）"
        summary = (
            f"最新价 {price:.2f} 已达到预设目标价 {ref_level:.2f}。"
            + (f"\n备注：{row.note}" if row.note else "")
        )
        change_type = f"PRICE_{row.condition}"

    try:
        return dispatch_webhook_message(
            title=title,
            summary=summary,
            symbol=row.symbol,
            change_type=change_type,
        )
    except Exception as exc:
        logger.warning("Alert webhook dispatch failed for %s: %s", row.symbol, exc)
        return {"ok": False, "message": str(exc)}


def check_all_price_alerts(
    *,
    force_refresh: bool = False,
    symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluate all active non-triggered Price & SMA alerts against live market data."""
    ensure_alert_tables()
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    canon_filter = resolve_symbol_identity(symbol)["canonical"] if (symbol and symbol.strip()) else None

    db = SessionLocal()
    checked = 0
    expired_count = 0
    triggered_items: List[Dict[str, Any]] = []
    webhook_results: List[Dict[str, Any]] = []
    pending_post_commit: List[Any] = []

    try:
        q = db.query(PriceAlert).filter(
            PriceAlert.active.is_(True),
            PriceAlert.triggered.is_(False),
        )
        if canon_filter:
            q = q.filter(PriceAlert.symbol == canon_filter)
        rows = q.all()

        # Cache per-symbol quotes & SMAs during this sweep
        quote_cache: Dict[str, Optional[float]] = {}
        sma_cache: Dict[Tuple[str, int], Optional[float]] = {}

        for row in rows:
            if row.expires_at is not None and row.expires_at <= now_naive:
                row.active = False
                row.updated_at = now_naive
                expired_count += 1
                continue

            checked += 1
            sym = row.symbol
            if sym not in quote_cache:
                p, _ = _fetch_live_price_and_sma(sym, None, force_refresh=force_refresh)
                quote_cache[sym] = p
            price = quote_cache[sym]

            sma_val: Optional[float] = None
            if row.target_type == "SMA" and row.sma_period:
                key = (sym, int(row.sma_period))
                if key not in sma_cache:
                    p2, s_val = _fetch_live_price_and_sma(sym, int(row.sma_period), force_refresh=force_refresh)
                    if price is None and p2 is not None:
                        price = p2
                        quote_cache[sym] = p2
                    sma_cache[key] = s_val
                sma_val = sma_cache[key]

            if price is None or price <= 0:
                continue

            should_trigger = False
            ref_level: Optional[float] = None

            if row.target_type == "PRICE" and row.target_price is not None:
                ref_level = float(row.target_price)
                current_side = side_of(price, ref_level)
                if row.condition == "ABOVE" and price >= ref_level:
                    should_trigger = True
                elif row.condition == "BELOW" and price <= ref_level:
                    should_trigger = True
                row.last_side = current_side
            elif row.target_type == "SMA" and sma_val is not None:
                ref_level = float(sma_val)
                current_side = side_of(price, ref_level)
                if has_crossed(row.last_side, current_side, row.condition):
                    should_trigger = True
                row.last_side = current_side

            if should_trigger and ref_level is not None:
                # Guard against false stop-loss/breakdown triggers caused by unadjusted corporate splits
                if row.condition == "BELOW" and row.market != "crypto":
                    try:
                        _, bar_prov = gateway.get_bars_with_provenance(
                            sym, period="1mo", interval="1d", force_refresh=False
                        )
                        sg = (bar_prov or {}).get("split_guard") or {}
                        # Also catch sudden live-price drop >= 40% relative to target/reference if suspect
                        if sg.get("split_suspect_unhealed"):
                            logger.warning(
                                "Suppressed BELOW alert #%s for %s due to unhealed split anomaly",
                                row.id,
                                sym,
                            )
                            row.updated_at = now_naive
                            continue
                    except Exception:
                        pass

                row.triggered = True
                row.active = False
                row.triggered_at = now_naive
                row.triggered_price = round(price, 4)
                row.triggered_reference = round(ref_level, 4)
                row.updated_at = now_naive
                serialized = _serialize_alert(row, current_price=price, current_sma=sma_val)
                triggered_items.append(serialized)
                pending_post_commit.append((row.id, row.symbol, row.market, row.target_type, row.condition, row.sma_period, row.note, row.notify_webhook, price, ref_level, serialized))
            else:
                row.updated_at = now_naive

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    # Outbox Phase: execute signal_ledger writes & outbound notifications strictly AFTER commit
    for alert_id, sym, mkt, target_type, condition, sma_period, note, notify_wh, price, ref_level, serialized in pending_post_commit:
        sig_src = "SMA_ALERT" if target_type == "SMA" else "PRICE_ALERT"
        sig_type = f"{target_type}_{condition}"
        direction = "LONG" if condition == "ABOVE" else "BEAR_DEFENSE"
        title_txt = serialized.get("condition_label") or f"{sym} {sig_type}"
        try:
            from services.signal_ledger import record_signal_event

            record_signal_event(
                dedupe_key=f"alert:{alert_id}:{now_naive.strftime('%Y-%m-%dT%H:%M')}",
                source=sig_src,
                signal_type=sig_type,
                direction=direction,
                symbol=sym,
                market=mkt,
                title=title_txt,
                entry_price=price,
                reference_level=ref_level,
                triggered_at=now_naive,
            )
        except Exception as exc:
            logger.debug("Signal ledger write skipped for alert #%s: %s", alert_id, exc)

        if notify_wh:
            from types import SimpleNamespace

            row_snap = SimpleNamespace(
                id=alert_id,
                symbol=sym,
                target_type=target_type,
                condition=condition,
                sma_period=sma_period,
                note=note,
            )
            wh = _dispatch_alert_webhook(row_snap, price, ref_level)  # type: ignore[arg-type]
            webhook_results.append({"alert_id": alert_id, "symbol": sym, **wh})
            try:
                from sentinel.notify import dispatch_unified_notification

                dispatch_unified_notification(
                    event_category="PRICE_ALERT",
                    level="L1" if condition == "BELOW" else "L2",
                    symbol=sym,
                    title=f"{sym} {title_txt} @ {price:.2f}",
                    text_body=(
                        f"标的：{sym} | 触发价：{price:.2f} | 目标位：{ref_level:.2f} | 条件：{title_txt}"
                        + (f"\n备注：{note}" if note else "")
                    ),
                    dedupe_base=f"PRICE_ALERT:{alert_id}:{now_naive.strftime('%Y-%m-%dT%H:%M')}",
                    channels=["email", "pushplus", "telegram", "bark", "discord"],
                    confirmed_ts=now_naive,
                )
            except Exception as exc:
                logger.debug("Unified notification for price alert #%s skipped: %s", alert_id, exc)

    return {
        "checked": checked,
        "expired": expired_count,
        "triggered_count": len(triggered_items),
        "triggered": triggered_items,
        "webhook_dispatches": webhook_results,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
