"""SQL storage for quotes, bars and fundamental records."""

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import or_
from sqlalchemy.dialects import sqlite as sqlite_dialect

from data_gateway.providers import safe_float
from data_gateway.quality import QualityStatus, normalize_quality_status
from database import engine
from models.market import FundamentalSnapshotRecord, HistoricalBar, StockQuote

from .common import (
    _BG_PERSIST_EXECUTOR,
    FINANCIAL_STATEMENT_6_FIELDS,
    FUNDAMENTAL_22_FIELDS,
    UPSERT_CHUNK_SIZE,
    logger,
)
from .periods import _merge_unique, _parse_iso_bar_date
from .sources import _sources


def _get_dialect_insert(db):
    dialect_name = db.bind.dialect.name if db.bind is not None else engine.dialect.name
    if dialect_name == "postgresql":
        from sqlalchemy.dialects import postgresql as pg_dialect

        return pg_dialect.insert
    if dialect_name == "sqlite":
        return sqlite_dialect.insert
    return None


class PersistenceMixin:
    # ------------------------------------------------------------------
    # SQLAlchemy Persistence Helpers (H9, MD-10 — single active DB layer)
    # ------------------------------------------------------------------
    def _save_quote_to_db_sync(self, data: Dict[str, Any]) -> None:
        canonical = data.get("canonical_symbol") or data["symbol"]
        _sources().ensure_market_tables()
        db = _sources().SessionLocal()
        try:
            q = db.query(StockQuote).filter_by(symbol=canonical).first()
            if not q:
                q = StockQuote(symbol=canonical)
                db.add(q)
            q.name = data.get("name")
            q.exchange = data.get("exchange", "US")
            q.currency = data.get("currency", "USD")
            q.price = float(data["price"])
            q.change = float(data.get("change") or 0.0)
            q.change_percent = float(data.get("change_percent") or 0.0)
            q.open = data.get("open")
            q.high = data.get("high")
            q.low = data.get("low")
            q.previous_close = data.get("previous_close")
            q.volume = float(data.get("volume") or 0.0)
            q.amount = safe_float(data.get("amount"))
            q.turnover_rate = safe_float(data.get("turnover_rate"))
            q.market_cap = data.get("market_cap")
            q.pe_ratio = data.get("pe_ratio")
            q.pb_ratio = data.get("pb_ratio")
            q.dividend_yield = data.get("dividend_yield")
            q.quality_status = normalize_quality_status(data.get("quality_status"))
            q.source = data.get("source", "yfinance")
            eff_naive = datetime.now(timezone.utc).replace(tzinfo=None)
            raw_up = data.get("updated_at")
            if isinstance(raw_up, str) and raw_up.strip():
                try:
                    dt_up = datetime.fromisoformat(raw_up.strip().replace("Z", "+00:00"))
                    eff_naive = (
                        dt_up.astimezone(timezone.utc).replace(tzinfo=None)
                        if dt_up.tzinfo is not None
                        else dt_up
                    )
                except ValueError:
                    pass
            q.updated_at = eff_naive
            db.commit()
        except Exception as exc:
            logger.error("Failed to save quote %s: %s", canonical, exc)
            db.rollback()
        finally:
            db.close()

    def _save_quote_to_db(self, data: Dict[str, Any]) -> None:
        if self._is_read_only_db_guard():
            return
        if self._should_defer_db_write():
            canonical = str(data.get("canonical_symbol") or data.get("symbol") or "")
            if not canonical:
                return
            with self._pending_quote_writes_lock:
                if canonical in self._pending_quote_writes:
                    return
                self._pending_quote_writes.add(canonical)
            payload_copy = dict(data)

            def _bg_save() -> None:
                try:
                    self._save_quote_to_db_sync(payload_copy)
                finally:
                    with self._pending_quote_writes_lock:
                        self._pending_quote_writes.discard(canonical)

            _BG_PERSIST_EXECUTOR.submit(_bg_save)
            return
        self._save_quote_to_db_sync(data)

    def _get_quote_from_db(self, canonical_symbol: str) -> Optional[Dict[str, Any]]:
        _sources().ensure_market_tables()
        db = _sources().SessionLocal()
        try:
            q = db.query(StockQuote).filter_by(symbol=canonical_symbol).first()
            if not q:
                return None
            updated_iso = (
                q.updated_at.replace(tzinfo=timezone.utc).isoformat()
                if q.updated_at is not None
                else datetime.now(timezone.utc).isoformat()
            )
            return {
                "symbol": q.symbol,
                "canonical_symbol": q.symbol,
                "name": q.name or q.symbol,
                "exchange": q.exchange or "US",
                "currency": q.currency or "USD",
                "price": q.price,
                "change": q.change if q.change is not None else 0.0,
                "change_percent": q.change_percent if q.change_percent is not None else 0.0,
                "open": q.open,
                "high": q.high,
                "low": q.low,
                "previous_close": q.previous_close,
                "volume": q.volume if q.volume is not None else 0.0,
                "amount": q.amount,
                "turnover_rate": q.turnover_rate,
                "market_cap": q.market_cap,
                "pe_ratio": q.pe_ratio,
                "pb_ratio": q.pb_ratio,
                "dividend_yield": q.dividend_yield,
                "fifty_two_week_high": None,
                "fifty_two_week_low": None,
                "quality_status": normalize_quality_status(q.quality_status),
                "source": q.source or "local_db_cache",
                "updated_at": updated_iso,
            }
        finally:
            db.close()

    def _upsert_bars_to_db(
        self,
        canonical_symbol: str,
        bars: List[Dict[str, Any]],
        source: str = "yfinance",
        adjustment_mode: str = "adjusted",
        market_tz: Optional[str] = None,
        currency: Optional[str] = None,
        replace_incompatible: bool = False,
        interval: str = "1d",
    ) -> int:
        if not bars or self._is_read_only_db_guard():
            return 0

        norm_iv = (interval or "1d").strip().lower()
        is_intraday = norm_iv in ("1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m")
        # Deduplicate in-memory by date (last wins) to prevent Postgres CardinalityViolation.
        deduped: Dict[str, Dict[str, Any]] = {}
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        for b in bars:
            if not isinstance(b, dict):
                continue
            raw_dt = str(b.get("date") or b.get("time") or "").strip()
            d_str = raw_dt.replace(" ", "T") if (is_intraday and len(raw_dt) >= 10) else _parse_iso_bar_date(raw_dt)
            if not d_str:
                continue
            o = safe_float(b.get("open"))
            h = safe_float(b.get("high"))
            low_price = safe_float(b.get("low"))
            c = safe_float(b.get("close"))
            v = safe_float(b.get("volume"))
            if o is None or h is None or low_price is None or c is None:
                continue
            if o <= 0 or h <= 0 or low_price <= 0 or c <= 0 or h < low_price:
                continue
            o_r = round(o, 8)
            h_r = round(max(h, o, c), 8)
            l_r = round(min(low_price, o, c), 8)
            c_r = round(c, 8)
            if o_r <= 0 or h_r <= 0 or l_r <= 0 or c_r <= 0:
                continue
            if not canonical_symbol.endswith("-USDT") and (
                round(o, 4) <= 0 or round(h, 4) <= 0 or round(low_price, 4) <= 0 or round(c, 4) <= 0
            ):
                continue
            v_r = round(max(0.0, v if v is not None else 0.0), 8)
            if not math.isfinite(v_r) or v_r < 0.0:
                v_r = 0.0
            raw_amt = safe_float(b.get("amount"))
            amt_r = round(raw_amt, 4) if (raw_amt is not None and math.isfinite(raw_amt) and raw_amt >= 0.0) else None
            raw_tr = safe_float(b.get("turnover_rate"))
            tr_r = round(raw_tr, 6) if (raw_tr is not None and math.isfinite(raw_tr) and raw_tr >= 0.0) else None
            deduped[d_str] = {
                "symbol": canonical_symbol,
                "interval": norm_iv,
                "date": d_str,
                "bar_end": b.get("bar_end"),
                "is_closed": bool(b.get("is_closed", True)),
                "open": o_r,
                "high": h_r,
                "low": l_r,
                "close": c_r,
                "adj_close": c_r if adjustment_mode in ("adjusted", "qfq") else None,
                "volume": v_r,
                "amount": amt_r,
                "turnover_rate": tr_r,
                "source": source,
                "adjustment_mode": adjustment_mode,
                "market_tz": market_tz,
                "currency": currency,
                "updated_at": now_naive,
            }

        rows = [deduped[d] for d in sorted(deduped.keys())]
        if not rows:
            return 0

        _sources().ensure_market_tables()
        db = _sources().SessionLocal()
        try:
            if replace_incompatible:
                db.query(HistoricalBar).filter(
                    HistoricalBar.symbol == canonical_symbol,
                    HistoricalBar.interval == norm_iv,
                    or_(
                        HistoricalBar.adjustment_mode.is_(None),
                        HistoricalBar.adjustment_mode != adjustment_mode,
                    ),
                ).delete(synchronize_session=False)

            dialect_insert = _get_dialect_insert(db)
            if dialect_insert is not None:
                table = HistoricalBar.__table__
                for i in range(0, len(rows), UPSERT_CHUNK_SIZE):
                    chunk = rows[i : i + UPSERT_CHUNK_SIZE]
                    stmt = dialect_insert(table).values(chunk)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["symbol", "interval", "date"],
                        set_={
                            "bar_end": stmt.excluded.bar_end,
                            "is_closed": stmt.excluded.is_closed,
                            "open": stmt.excluded.open,
                            "high": stmt.excluded.high,
                            "low": stmt.excluded.low,
                            "close": stmt.excluded.close,
                            "adj_close": stmt.excluded.adj_close,
                            "volume": stmt.excluded.volume,
                            "amount": stmt.excluded.amount,
                            "turnover_rate": stmt.excluded.turnover_rate,
                            "source": stmt.excluded.source,
                            "adjustment_mode": stmt.excluded.adjustment_mode,
                            "market_tz": stmt.excluded.market_tz,
                            "currency": stmt.excluded.currency,
                            "updated_at": stmt.excluded.updated_at,
                        },
                    )
                    db.execute(stmt)
            else:
                existing_map = {
                    r.date: r
                    for r in db.query(HistoricalBar)
                    .filter_by(symbol=canonical_symbol, interval=norm_iv)
                    .all()
                }
                for row in rows:
                    rec = existing_map.get(row["date"])
                    if rec is None:
                        db.add(HistoricalBar(**row))
                    else:
                        for col, val in row.items():
                            setattr(rec, col, val)

            db.commit()
            try:
                self.cache.delete(f"db_bars:{canonical_symbol}:{norm_iv}")
            except Exception:
                pass
            return len(rows)
        except Exception as exc:
            logger.error("Error upserting historical bars for %s: %s", canonical_symbol, exc)
            db.rollback()
            return 0
        finally:
            db.close()

    def _load_bars_from_db(
        self, canonical_symbol: str, interval: str = "1d"
    ) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        _sources().ensure_market_tables()
        norm_iv = (interval or "1d").strip().lower()
        is_intraday = norm_iv in ("1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m")

        use_remote_cache = self._should_defer_db_write()
        db_cache_key = f"db_bars:{canonical_symbol}:{norm_iv}"
        if use_remote_cache:
            cached_db = self.cache.get(db_cache_key)
            if isinstance(cached_db, tuple) and len(cached_db) == 2:
                return list(cached_db[0]), (dict(cached_db[1]) if isinstance(cached_db[1], dict) else None)

        def _query_db() -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
            db = _sources().SessionLocal()
            try:
                rows = (
                    db.query(
                        HistoricalBar.date,
                        HistoricalBar.open,
                        HistoricalBar.high,
                        HistoricalBar.low,
                        HistoricalBar.close,
                        HistoricalBar.volume,
                        HistoricalBar.amount,
                        HistoricalBar.turnover_rate,
                        HistoricalBar.adjustment_mode,
                        HistoricalBar.source,
                        HistoricalBar.market_tz,
                        HistoricalBar.currency,
                        HistoricalBar.updated_at,
                    )
                    .filter_by(symbol=canonical_symbol, interval=norm_iv)
                    .order_by(HistoricalBar.date.asc())
                    .all()
                )
                if not rows:
                    return [], None

                bars: List[Dict[str, Any]] = []
                modes: Set[str] = set()
                latest_updated: Optional[datetime] = None
                last_source: Optional[str] = None
                last_tz: Optional[str] = None
                last_ccy: Optional[str] = None

                for (
                    r_date,
                    r_open,
                    r_high,
                    r_low,
                    r_close,
                    r_volume,
                    r_amount,
                    r_turnover_rate,
                    r_adjustment_mode,
                    r_source,
                    r_market_tz,
                    r_currency,
                    r_updated_at,
                ) in rows:
                    d_str = str(r_date).strip() if (is_intraday and r_date) else _parse_iso_bar_date(r_date)
                    if not d_str:
                        continue
                    o = safe_float(r_open)
                    h = safe_float(r_high)
                    low_price = safe_float(r_low)
                    c = safe_float(r_close)
                    v = safe_float(r_volume)
                    if o is None or h is None or low_price is None or c is None:
                        continue
                    if o <= 0 or h <= 0 or low_price <= 0 or c <= 0 or h < low_price:
                        continue
                    o_r = round(o, 8)
                    h_r = round(max(h, o, c), 8)
                    l_r = round(min(low_price, o, c), 8)
                    c_r = round(c, 8)
                    if o_r <= 0 or h_r <= 0 or l_r <= 0 or c_r <= 0:
                        continue
                    bar_item: Dict[str, Any] = {
                        "date": d_str,
                        "open": o_r,
                        "high": h_r,
                        "low": l_r,
                        "close": c_r,
                        "volume": round(max(0.0, v if v is not None else 0.0), 8),
                    }
                    if r_amount is not None and math.isfinite(float(r_amount)) and float(r_amount) >= 0.0:
                        bar_item["amount"] = round(float(r_amount), 4)
                    if (
                        r_turnover_rate is not None
                        and math.isfinite(float(r_turnover_rate))
                        and float(r_turnover_rate) >= 0.0
                    ):
                        bar_item["turnover_rate"] = round(float(r_turnover_rate), 6)
                    bars.append(bar_item)
                    modes.add(r_adjustment_mode if r_adjustment_mode else "unknown")
                    if r_source:
                        last_source = r_source
                    if r_market_tz:
                        last_tz = r_market_tz
                    if r_currency:
                        last_ccy = r_currency
                    if r_updated_at is not None:
                        if latest_updated is None or r_updated_at > latest_updated:
                            latest_updated = r_updated_at

                if not bars:
                    return [], None

                updated_iso = (
                    latest_updated.replace(tzinfo=timezone.utc).isoformat()
                    if latest_updated is not None
                    else datetime.now(timezone.utc).isoformat()
                )
                meta = {
                    "source": last_source or "local_db_cache",
                    "updated_at": updated_iso,
                    "market_tz": last_tz,
                    "currency": last_ccy,
                    "adjustment_modes": modes,
                }
                if use_remote_cache:
                    self.cache.set(db_cache_key, (bars, meta), ttl_seconds=60)
                return bars, meta
            finally:
                db.close()

        if use_remote_cache:
            res, _ = self.resilience.run_coalesced(f"load_db_bars:{canonical_symbol}:{norm_iv}", _query_db)
            return list(res[0]), (dict(res[1]) if isinstance(res[1], dict) else None)
        return _query_db()

    def _upsert_fundamentals_to_db(self, snapshot: Dict[str, Any]) -> None:
        from data_gateway.pit_fundamentals import attach_pit_metadata, to_naive_utc

        snapshot = attach_pit_metadata(snapshot)
        canonical = snapshot["canonical_symbol"]
        prov = snapshot.get("provenance") or {}
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        fetched_naive = to_naive_utc(prov.get("fetched_at")) or now_naive
        disclosed_naive = to_naive_utc(snapshot["disclosed_at_utc"])
        available_naive = to_naive_utc(snapshot["available_at_utc"])

        row: Dict[str, Any] = {
            "symbol": canonical,
            "canonical_symbol": canonical,
            "name": snapshot.get("name"),
            "market": snapshot.get("market"),
            "market_timezone": snapshot.get("market_timezone"),
            "currency": snapshot.get("currency"),
            "source": prov.get("source") or "yfinance",
            "quality_status": normalize_quality_status(prov.get("quality_status")),
            "disclosed_at_utc": disclosed_naive,
            "available_at_utc": available_naive,
            "sec_report_period": snapshot.get("sec_report_period"),
            "fetched_at": fetched_naive,
            "updated_at": now_naive,
        }
        for field_name in (*FUNDAMENTAL_22_FIELDS, *FINANCIAL_STATEMENT_6_FIELDS):
            row[field_name] = snapshot.get(field_name)

        _sources().ensure_market_tables()
        db = _sources().SessionLocal()
        try:
            dialect_insert = _get_dialect_insert(db)
            if dialect_insert is not None:
                table = FundamentalSnapshotRecord.__table__
                stmt = dialect_insert(table).values(row)
                update_cols = {
                    k: getattr(stmt.excluded, k) for k in row.keys() if k != "symbol"
                }
                stmt = stmt.on_conflict_do_update(index_elements=["symbol"], set_=update_cols)
                db.execute(stmt)
            else:
                rec = db.query(FundamentalSnapshotRecord).filter_by(symbol=canonical).first()
                if rec is None:
                    db.add(FundamentalSnapshotRecord(**row))
                else:
                    for k, v in row.items():
                        setattr(rec, k, v)
            db.commit()
        except Exception as exc:
            logger.error("Error persisting fundamentals for %s: %s", canonical, exc)
            db.rollback()
        finally:
            db.close()

    def _get_fundamentals_from_db(
        self, ident: Dict[str, str], tried: List[str]
    ) -> Optional[Dict[str, Any]]:
        from data_gateway.pit_fundamentals import attach_pit_metadata

        _sources().ensure_market_tables()
        db = _sources().SessionLocal()
        try:
            rec = (
                db.query(FundamentalSnapshotRecord)
                .filter_by(symbol=ident["canonical"])
                .first()
            )
            if rec is None:
                return None

            fetched_iso = (
                rec.fetched_at.replace(tzinfo=timezone.utc).isoformat()
                if rec.fetched_at is not None
                else datetime.now(timezone.utc).isoformat()
            )
            disclosed_iso = (
                rec.disclosed_at_utc.replace(tzinfo=timezone.utc).isoformat()
                if getattr(rec, "disclosed_at_utc", None) is not None
                else None
            )
            available_iso = (
                rec.available_at_utc.replace(tzinfo=timezone.utc).isoformat()
                if getattr(rec, "available_at_utc", None) is not None
                else None
            )
            mkt = rec.market or ident["market"]
            trading_ccy = ident["currency"] if mkt == "hk_equity" else (rec.currency or ident["currency"])
            fin_ccy = rec.currency or trading_ccy
            payload: Dict[str, Any] = {
                "symbol": ident["input"],
                "canonical_symbol": rec.canonical_symbol or ident["canonical"],
                "name": rec.name or ident["canonical"],
                "market": mkt,
                "asset_class": "crypto" if mkt == "crypto" else "equity",
                "market_timezone": rec.market_timezone or ident["timezone"],
                "currency": trading_ccy,
                "financial_currency": fin_ccy,
            }
            for field_name in (*FUNDAMENTAL_22_FIELDS, *FINANCIAL_STATEMENT_6_FIELDS):
                payload[field_name] = getattr(rec, field_name, None)
            dy_cached = safe_float(payload.get("dividend_yield"))
            if dy_cached is not None and dy_cached > 0.20 and "yfinance" in str(rec.source or "").lower():
                payload["dividend_yield"] = round(dy_cached / 100.0, 6)
            if mkt in ("a_share", "hk_equity"):
                pb_c = safe_float(payload.get("pb"))
                if pb_c is not None and pb_c <= 0.0:
                    payload["pb"] = None
            payload["provenance"] = {
                "source": rec.source or "local_db_cache",
                "quality_status": QualityStatus.STALE,
                "fetched_at": fetched_iso,
                "fallback_chain_tried": _merge_unique(tried, ["local_db_cache"]),
                "cache_hit": True,
            }
            return attach_pit_metadata(
                payload,
                disclosed_at_utc=disclosed_iso,
                available_at_utc=available_iso,
            )
        finally:
            db.close()
