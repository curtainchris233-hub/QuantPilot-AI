import logging
import time
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np
import yfinance as yf
from database import SessionLocal
from models.market import StockQuote, HistoricalBar, DataSourceHealth
from data_gateway.quality import assess_data_quality, QualityStatus

logger = logging.getLogger(__name__)

class MarketDataGateway:
    def __init__(self):
        self._quote_cache: Dict[str, Dict[str, Any]] = {}
        self._cache_expiry: Dict[str, float] = {}
        self._cache_ttl_seconds = 15 * 60  # 15 minutes
        self.sources = ["yfinance", "stooq", "akshare"]

    def _record_health(self, source_name: str, latency_ms: float, success: bool, err_msg: str = ""):
        db = SessionLocal()
        try:
            record = db.query(DataSourceHealth).filter_by(source_name=source_name).first()
            if not record:
                record = DataSourceHealth(source_name=source_name)
                db.add(record)
            record.latency_ms = round(latency_ms, 2)
            record.last_sync_at = datetime.utcnow()
            if success:
                record.status = "HEALTHY"
                record.details = "Operational"
            else:
                record.status = "DEGRADED"
                record.error_count += 1
                record.details = err_msg[:250]
            db.commit()
        except Exception as e:
            logger.error(f"Error saving data source health: {e}")
            db.rollback()
        finally:
            db.close()

    def get_quote(self, symbol: str, force_refresh: bool = False) -> Dict[str, Any]:
        symbol = symbol.upper().strip()
        now = time.time()
        
        # Check in-memory cache
        if not force_refresh and symbol in self._quote_cache:
            if now < self._cache_expiry.get(symbol, 0):
                return self._quote_cache[symbol]

        start_time = time.time()
        quote_data = None
        source_used = "yfinance"

        try:
            ticker = yf.Ticker(symbol)
            fast = getattr(ticker, "fast_info", None)
            info = {}
            
            price = None
            prev_close = None
            volume = 0.0
            high = None
            low = None
            open_price = None

            if fast:
                try:
                    price = float(fast.last_price or fast.lastPrice or 0.0)
                    prev_close = float(fast.previous_close or fast.previousClose or price)
                    volume = float(fast.last_volume or 0.0)
                    open_price = float(fast.open or price)
                    high = float(fast.day_high or fast.dayHigh or price)
                    low = float(fast.day_low or fast.dayLow or price)
                except Exception:
                    pass

            if not price or price <= 0:
                # Fallback to ticker.history(period="1d")
                hist = ticker.history(period="2d")
                if not hist.empty:
                    last_row = hist.iloc[-1]
                    price = float(last_row["Close"])
                    open_price = float(last_row["Open"])
                    high = float(last_row["High"])
                    low = float(last_row["Low"])
                    volume = float(last_row["Volume"])
                    prev_close = float(hist.iloc[-2]["Close"]) if len(hist) > 1 else open_price

            if price and price > 0:
                change = price - prev_close if prev_close else 0.0
                change_pct = (change / prev_close * 100.0) if prev_close and prev_close > 0 else 0.0

                try:
                    info = ticker.info or {}
                except Exception:
                    info = {}

                quote_data = {
                    "symbol": symbol,
                    "name": info.get("shortName") or info.get("longName") or symbol,
                    "exchange": info.get("exchange", "US"),
                    "currency": info.get("currency", "USD"),
                    "price": round(price, 4),
                    "change": round(change, 4),
                    "change_percent": round(change_pct, 2),
                    "open": round(open_price or price, 4),
                    "high": round(high or price, 4),
                    "low": round(low or price, 4),
                    "previous_close": round(prev_close or price, 4),
                    "volume": float(volume),
                    "market_cap": info.get("marketCap"),
                    "pe_ratio": info.get("trailingPE") or info.get("forwardPE"),
                    "pb_ratio": info.get("priceToBook"),
                    "dividend_yield": info.get("dividendYield"),
                    "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
                    "fifty_two_week_low": info.get("fiftyTwoWeekLow"),
                    "source": "yfinance",
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }

                latency = (time.time() - start_time) * 1000
                self._record_health("yfinance", latency, True)

        except Exception as e:
            latency = (time.time() - start_time) * 1000
            self._record_health("yfinance", latency, False, str(e))
            logger.warning(f"yfinance quote fetch failed for {symbol}: {e}")

        # If live fetch succeeded, assess quality and persist
        if quote_data:
            quote_data["quality_status"] = assess_data_quality(quote_data)
            self._quote_cache[symbol] = quote_data
            self._cache_expiry[symbol] = now + self._cache_ttl_seconds
            self._save_quote_to_db(quote_data)
            return quote_data

        # Fallback to database cached quote
        db_quote = self._get_quote_from_db(symbol)
        if db_quote:
            db_quote["quality_status"] = QualityStatus.STALE
            return db_quote

        # Return unavailable record
        return {
            "symbol": symbol,
            "name": symbol,
            "price": 0.0,
            "change": 0.0,
            "change_percent": 0.0,
            "quality_status": QualityStatus.UNAVAILABLE,
            "source": "none",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "error": f"Real quote unavailable for {symbol}"
        }

    def get_historical_bars(self, symbol: str, period: str = "1y", interval: str = "1d") -> List[Dict[str, Any]]:
        symbol = symbol.upper().strip()
        start_time = time.time()
        
        try:
            ticker = yf.Ticker(symbol)
            df = ticker.history(period=period, interval=interval)
            
            if df.empty:
                logger.warning(f"No bars returned from yfinance for {symbol}")
                return self._get_bars_from_db(symbol)

            bars = []
            db_bars = []
            
            for index, row in df.iterrows():
                date_str = index.strftime("%Y-%m-%d")
                o = float(row["Open"])
                h = float(row["High"])
                l = float(row["Low"])
                c = float(row["Close"])
                v = float(row["Volume"])

                bar_dict = {
                    "date": date_str,
                    "open": round(o, 4),
                    "high": round(h, 4),
                    "low": round(l, 4),
                    "close": round(c, 4),
                    "volume": float(v)
                }
                bars.append(bar_dict)

            latency = (time.time() - start_time) * 1000
            self._record_health("yfinance", latency, True)
            
            # Persist to local DB asynchronously or in batch
            self._save_bars_to_db(symbol, bars)
            return bars

        except Exception as e:
            latency = (time.time() - start_time) * 1000
            self._record_health("yfinance", latency, False, str(e))
            logger.error(f"Error fetching historical bars for {symbol}: {e}")
            return self._get_bars_from_db(symbol)

    def get_market_overview(self) -> Dict[str, Any]:
        indices = ["SPY", "QQQ", "DIA", "^VIX"]
        results = {}
        for sym in indices:
            results[sym] = self.get_quote(sym)

        # Only derive market_regime from a real, positive VIX reading.
        # When ^VIX is UNAVAILABLE (or carries the 0.0 missing-price sentinel),
        # return None instead of fabricating 18.0 or classifying 0.0 as COMPLACENT.
        vix = results.get("^VIX", {})
        vix_raw = vix.get("price")
        vix_available = (
            vix.get("quality_status") != QualityStatus.UNAVAILABLE
            and isinstance(vix_raw, (int, float))
            and not np.isnan(vix_raw)
            and not np.isinf(vix_raw)
            and float(vix_raw) > 0
        )

        if vix_available:
            vix_price: Optional[float] = float(vix_raw)
            if vix_price > 25.0:
                regime: Optional[str] = "HIGH_VOLATILITY"
            elif vix_price < 14.0:
                regime = "COMPLACENT"
            else:
                regime = "NORMAL"
        else:
            vix_price = None
            regime = None

        return {
            "indices": results,
            "market_regime": regime,
            "vix_level": vix_price,
            "vix_available": vix_available,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    def _save_quote_to_db(self, data: Dict[str, Any]):
        db = SessionLocal()
        try:
            q = db.query(StockQuote).filter_by(symbol=data["symbol"]).first()
            if not q:
                q = StockQuote(symbol=data["symbol"])
                db.add(q)
            q.name = data.get("name")
            q.exchange = data.get("exchange", "US")
            q.currency = data.get("currency", "USD")
            q.price = data["price"]
            q.change = data.get("change", 0.0)
            q.change_percent = data.get("change_percent", 0.0)
            q.open = data.get("open")
            q.high = data.get("high")
            q.low = data.get("low")
            q.previous_close = data.get("previous_close")
            q.volume = data.get("volume", 0.0)
            q.market_cap = data.get("market_cap")
            q.pe_ratio = data.get("pe_ratio")
            q.pb_ratio = data.get("pb_ratio")
            q.dividend_yield = data.get("dividend_yield")
            q.quality_status = data.get("quality_status", "REALTIME")
            q.source = data.get("source", "yfinance")
            q.updated_at = datetime.utcnow()
            db.commit()
        except Exception as e:
            logger.error(f"Failed to save quote {data.get('symbol')}: {e}")
            db.rollback()
        finally:
            db.close()

    def _get_quote_from_db(self, symbol: str) -> Optional[Dict[str, Any]]:
        db = SessionLocal()
        try:
            q = db.query(StockQuote).filter_by(symbol=symbol).first()
            if q:
                return {
                    "symbol": q.symbol,
                    "name": q.name,
                    "exchange": q.exchange,
                    "currency": q.currency,
                    "price": q.price,
                    "change": q.change,
                    "change_percent": q.change_percent,
                    "open": q.open,
                    "high": q.high,
                    "low": q.low,
                    "previous_close": q.previous_close,
                    "volume": q.volume,
                    "market_cap": q.market_cap,
                    "pe_ratio": q.pe_ratio,
                    "pb_ratio": q.pb_ratio,
                    "dividend_yield": q.dividend_yield,
                    "quality_status": q.quality_status,
                    "source": q.source,
                    "updated_at": q.updated_at.isoformat() if q.updated_at else datetime.utcnow().isoformat()
                }
            return None
        finally:
            db.close()

    def _save_bars_to_db(self, symbol: str, bars: List[Dict[str, Any]]):
        if not bars:
            return
        db = SessionLocal()
        try:
            # Simple sync of latest 100 bars
            existing_dates = set(
                d[0] for d in db.query(HistoricalBar.date).filter_by(symbol=symbol).all()
            )
            new_records = []
            for b in bars:
                if b["date"] not in existing_dates:
                    new_records.append(
                        HistoricalBar(
                            symbol=symbol,
                            date=b["date"],
                            open=b["open"],
                            high=b["high"],
                            low=b["low"],
                            close=b["close"],
                            volume=b["volume"],
                            source="yfinance"
                        )
                    )
            if new_records:
                db.bulk_save_objects(new_records)
                db.commit()
        except Exception as e:
            logger.error(f"Error bulk saving bars for {symbol}: {e}")
            db.rollback()
        finally:
            db.close()

    def _get_bars_from_db(self, symbol: str) -> List[Dict[str, Any]]:
        db = SessionLocal()
        try:
            rows = db.query(HistoricalBar).filter_by(symbol=symbol).order_by(HistoricalBar.date.asc()).all()
            return [
                {
                    "date": r.date,
                    "open": r.open,
                    "high": r.high,
                    "low": r.low,
                    "close": r.close,
                    "volume": r.volume
                }
                for r in rows
            ]
        finally:
            db.close()

gateway = MarketDataGateway()
