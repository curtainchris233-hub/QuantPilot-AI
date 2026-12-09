"""Strict OHLCV validation and session-aware 60m -> 4h aggregation.

The validator never silently repairs an invalid bar.  Invalid bars are removed
and retained as structured rejection evidence so callers can refuse to feed
them into charts, indicators, scanners or backtests.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo


INTERVAL_SECONDS: Dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "60m": 3600,
    "1h": 3600,
    "4h": 14400,
    "240m": 14400,
}

_INTRADAY_INTERVALS = frozenset(INTERVAL_SECONDS)
_EQUITY_MARKETS = frozenset({"us_equity", "hk_equity", "a_share"})
_MARKET_SESSIONS: Dict[str, Tuple[Tuple[time, time], ...]] = {
    "us_equity": ((time(9, 30), time(16, 0)),),
    "a_share": ((time(9, 30), time(11, 30)), (time(13, 0), time(15, 0))),
    # HK's lunch break makes a four-hour bucket cross an incomplete morning
    # segment in common 60m feeds.  The session map still lets the aggregator
    # prove that fact and return UNSUPPORTED rather than stitching bad bars.
    "hk_equity": ((time(9, 30), time(12, 0)), (time(13, 0), time(16, 0))),
}


class BarSeriesValidationError(ValueError, RuntimeError):
    """Raised when strict consumers must reject a whole series."""

    def __init__(self, result: "BarValidationResult") -> None:
        self.result = result
        super().__init__(
            f"Bar series rejected: {len(result.rejections)} invalid bar(s) "
            f"(codes={','.join(result.rejection_codes) or 'UNKNOWN'})"
        )


class UnsupportedAggregationError(ValueError):
    """Raised when 60m bars cannot form genuine, closed 4h bars."""

    def __init__(self, code: str, message: str, result: Optional["AggregationResult"] = None) -> None:
        self.code = code
        self.result = result
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class BarRejection:
    index: int
    code: str
    message: str
    timestamp: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "code": self.code,
            "message": self.message,
            "timestamp": self.timestamp,
        }


@dataclass
class BarValidationResult:
    valid_bars: List[Dict[str, Any]] = field(default_factory=list)
    rejections: List[BarRejection] = field(default_factory=list)
    total_bars: int = 0

    @property
    def ok(self) -> bool:
        return bool(self.valid_bars) and not self.rejections

    @property
    def status(self) -> str:
        if self.valid_bars and not self.rejections:
            return "OK"
        if self.valid_bars:
            return "PARTIAL"
        return "INVALID_PAYLOAD"

    @property
    def rejection_codes(self) -> List[str]:
        seen = set()
        out: List[str] = []
        for item in self.rejections:
            if item.code not in seen:
                seen.add(item.code)
                out.append(item.code)
        return out

    def metadata(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "input_count": self.total_bars,
            "accepted_count": len(self.valid_bars),
            "rejected_count": len(self.rejections),
            "rejection_codes": self.rejection_codes,
            "rejections": [item.as_dict() for item in self.rejections[:50]],
        }

    def raise_if_rejected(self) -> "BarValidationResult":
        if self.rejections:
            raise BarSeriesValidationError(self)
        return self


@dataclass
class AggregationResult:
    bars: List[Dict[str, Any]] = field(default_factory=list)
    rejections: List[BarRejection] = field(default_factory=list)
    skipped: List[Dict[str, Any]] = field(default_factory=list)
    input_count: int = 0
    status: str = "OK"
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    #: 非错误的说明（例如"尾段桶因收盘提前结束"）。与 error_message 分开，避免
    #: 正常会话被渲染成故障。
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.bars)

    def metadata(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "input_count": self.input_count,
            "aggregated_count": len(self.bars),
            "rejected_count": len(self.rejections),
            "skipped_count": len(self.skipped),
            "rejection_codes": sorted({item.code for item in self.rejections}),
            "rejections": [item.as_dict() for item in self.rejections[:50]],
            "skipped": list(self.skipped[:50]),
            "error_code": self.error_code,
            "error_message": self.error_message,
            "notes": list(self.notes),
        }


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _parse_local_datetime(raw: Any, tz: ZoneInfo) -> Tuple[Optional[datetime], bool]:
    """Return (timezone-aware local datetime, had_explicit_time)."""
    if isinstance(raw, datetime):
        if raw.tzinfo is None:
            return raw.replace(tzinfo=tz), raw.time() != time(0, 0)
        return raw.astimezone(tz), True
    if isinstance(raw, date):
        return datetime.combine(raw, time(0, 0), tzinfo=tz), False
    if not isinstance(raw, str):
        return None, False
    text = raw.strip()
    if not text:
        return None, False
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            parsed = datetime.strptime(text, fmt).replace(tzinfo=tz)
            return parsed, True
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed_date = date.fromisoformat(text[:10])
        except ValueError:
            return None, False
        return datetime.combine(parsed_date, time(0, 0), tzinfo=tz), False
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=tz), parsed.time() != time(0, 0)
    return parsed.astimezone(tz), True


def _bar_datetime(
    bar: Dict[str, Any],
    interval: str,
    tz: ZoneInfo,
) -> Tuple[Optional[datetime], bool]:
    intraday = interval in _INTRADAY_INTERVALS
    if intraday:
        raw_epoch = bar.get("time")
        if raw_epoch is not None and not isinstance(raw_epoch, bool):
            number = _number(raw_epoch)
            if number is not None and number > 0:
                try:
                    return datetime.fromtimestamp(number, tz=zoneinfo_utc()).astimezone(tz), True
                except (OverflowError, OSError, ValueError):
                    return None, False
        for key in ("datetime", "label", "date"):
            local_dt, has_time = _parse_local_datetime(bar.get(key), tz)
            if local_dt is not None:
                return local_dt, has_time
        return None, False

    for key in ("date", "datetime", "label"):
        local_dt, has_time = _parse_local_datetime(bar.get(key), tz)
        if local_dt is not None:
            return local_dt, has_time
    return None, False


def zoneinfo_utc() -> timezone:
    return timezone.utc


def _interval_seconds(interval: str) -> Optional[int]:
    key = str(interval or "").strip().lower()
    if key in INTERVAL_SECONDS:
        return INTERVAL_SECONDS[key]
    if key in ("1d", "1wk", "1w", "1mo"):
        return None
    return None


def _rejection(
    index: int,
    code: str,
    message: str,
    local_dt: Optional[datetime] = None,
) -> BarRejection:
    return BarRejection(
        index=index,
        code=code,
        message=message,
        timestamp=local_dt.isoformat() if local_dt is not None else None,
    )


def validate_bar_series(
    bars: Iterable[Dict[str, Any]],
    *,
    interval: str = "1d",
    market: Optional[str] = None,
    timezone_name: str = "UTC",
    now_utc: Optional[datetime] = None,
    require_closed: bool = False,
    max_future_skew_seconds: float = 0.0,
) -> BarValidationResult:
    """Validate and filter OHLCV bars without repairing invalid values.

    Rejections cover: missing/invalid timestamps, future bars, duplicate
    timestamps, unclosed bars when requested, non-finite/non-positive prices,
    impossible high/low relationships and negative volume.
    """
    try:
        tz = ZoneInfo(str(timezone_name or "UTC"))
    except Exception:
        tz = ZoneInfo("UTC")
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_utc_value = now.astimezone(timezone.utc)
    interval_key = str(interval or "1d").strip().lower()
    span = _interval_seconds(interval_key)
    intraday = interval_key in _INTRADAY_INTERVALS

    result = BarValidationResult()
    seen_times = set()
    keyed: List[Tuple[datetime, Dict[str, Any]]] = []

    source_bars = list(bars) if bars is not None else []
    result.total_bars = len(source_bars)
    for index, raw_bar in enumerate(source_bars):
        if not isinstance(raw_bar, dict):
            result.rejections.append(_rejection(index, "INVALID_BAR_TYPE", "bar must be an object"))
            continue
        local_dt, has_time = _bar_datetime(raw_bar, interval_key, tz)
        if local_dt is None:
            result.rejections.append(_rejection(index, "INVALID_TIMESTAMP", "missing or unparseable timestamp"))
            continue
        if intraday and not has_time:
            result.rejections.append(
                _rejection(index, "MISSING_BAR_TIME", "intraday bar has a date but no clock time", local_dt)
            )
            continue

        utc_dt = local_dt.astimezone(timezone.utc)
        if utc_dt.timestamp() > now_utc_value.timestamp() + float(max_future_skew_seconds):
            result.rejections.append(
                _rejection(index, "FUTURE_BAR", "bar starts after the evaluation clock", local_dt)
            )
            continue
        bar_span = span
        raw_bar_minutes = raw_bar.get("bar_minutes")
        if intraday and raw_bar_minutes is not None:
            explicit_minutes = _number(raw_bar_minutes)
            if explicit_minutes is not None and explicit_minutes > 0:
                # Session-clipped buckets declare their real width (e.g. a 150-minute
                # US 13:30 bucket) so the close check does not wait for a 240-minute span.
                bar_span = explicit_minutes * 60.0
        if intraday and bar_span is not None:
            end_ts = utc_dt.timestamp() + bar_span
            if end_ts > now_utc_value.timestamp() + float(max_future_skew_seconds):
                if require_closed:
                    result.rejections.append(
                        _rejection(index, "BAR_NOT_CLOSED", "bar end is after the evaluation clock", local_dt)
                    )
                    continue
            elif require_closed and raw_bar.get("closed") is False:
                result.rejections.append(
                    _rejection(index, "BAR_NOT_CLOSED", "source marked the bar as open", local_dt)
                )
                continue
        if require_closed and raw_bar.get("closed") is False:
            result.rejections.append(
                _rejection(index, "BAR_NOT_CLOSED", "source marked the bar as open", local_dt)
            )
            continue
        if require_closed and not intraday and not _daily_bar_is_closed(local_dt, market, now_utc_value):
            # 日线此前完全不判收盘：当天进行中的日线在 require_closed=True 下照样通过，
            # 指标/信号因此吃到未完成的一天。日线也要按当地收盘时间判。
            result.rejections.append(
                _rejection(index, "BAR_NOT_CLOSED", "daily bar's session has not closed yet", local_dt)
            )
            continue

        duplicate_key: Any = utc_dt.isoformat()
        if not intraday:
            duplicate_key = local_dt.date().isoformat()
        if duplicate_key in seen_times:
            result.rejections.append(
                _rejection(index, "DUPLICATE_TIMESTAMP", "duplicate timestamp in the same series", local_dt)
            )
            continue
        seen_times.add(duplicate_key)

        open_value = _number(raw_bar.get("open"))
        high_value = _number(raw_bar.get("high"))
        low_value = _number(raw_bar.get("low"))
        close_value = _number(raw_bar.get("close"))
        volume_value = _number(raw_bar.get("volume"))
        if any(value is None for value in (open_value, high_value, low_value, close_value, volume_value)):
            result.rejections.append(
                _rejection(index, "INVALID_OHLCV_NUMBER", "OHLCV must all be finite numbers", local_dt)
            )
            continue
        assert open_value is not None
        assert high_value is not None
        assert low_value is not None
        assert close_value is not None
        assert volume_value is not None
        if min(open_value, high_value, low_value, close_value) <= 0:
            result.rejections.append(
                _rejection(index, "NON_POSITIVE_PRICE", "OHLC prices must be strictly positive", local_dt)
            )
            continue
        if volume_value < 0:
            result.rejections.append(
                _rejection(index, "NEGATIVE_VOLUME", "volume must be non-negative", local_dt)
            )
            continue
        if high_value < low_value:
            result.rejections.append(
                _rejection(index, "OHLC_HIGH_LOW", "high must be greater than or equal to low", local_dt)
            )
            continue
        if high_value < max(open_value, close_value):
            result.rejections.append(
                _rejection(index, "OHLC_HIGH_INVALID", "high must be at least max(open, close)", local_dt)
            )
            continue
        if low_value > min(open_value, close_value):
            result.rejections.append(
                _rejection(index, "OHLC_LOW_INVALID", "low must be at most min(open, close)", local_dt)
            )
            continue

        normalized = dict(raw_bar)
        normalized["open"] = open_value
        normalized["high"] = high_value
        normalized["low"] = low_value
        normalized["close"] = close_value
        normalized["volume"] = volume_value
        # "收盘打印"：零成交量且 OHLC 完全相同的一根，通常是数据源的结算打印，
        # 不是真实成交。不删除（可能是真实停牌），但明确标记，供 ATR/量比/聚合识别。
        if volume_value == 0 and open_value == high_value == low_value == close_value:
            normalized["synthetic_close"] = True
        keyed.append((local_dt, normalized))

    keyed.sort(key=lambda item: item[0])
    result.valid_bars = [bar for _, bar in keyed]
    return result


def _session_position(
    local_dt: datetime,
    market: str,
) -> Tuple[Optional[int], Optional[int]]:
    """Map a local timestamp to (trading-minute offset, remaining segment minutes).

    Lunch breaks are skipped, so the A-share 13:00 bar is two trading hours
    after the 09:30 open and can occupy the third hourly slot of the day.
    """
    sessions = _MARKET_SESSIONS.get(market)
    if not sessions:
        return None, None
    clock = local_dt.time().replace(microsecond=0)
    elapsed = 0
    for open_time, close_time in sessions:
        open_minutes = open_time.hour * 60 + open_time.minute
        close_minutes = close_time.hour * 60 + close_time.minute
        clock_minutes = clock.hour * 60 + clock.minute
        if open_time <= clock < close_time:
            offset = elapsed + (clock_minutes - open_minutes)
            remaining = close_minutes - clock_minutes
            return offset, remaining
        elapsed += close_minutes - open_minutes
    return None, None


def _daily_bar_is_closed(
    local_dt: datetime,
    market: Optional[str],
    now_utc: datetime,
) -> bool:
    """Whether the daily bar labelled by local_dt has finished its trading day.

    Equity markets close inside the labelled local date; crypto (and unknown
    markets) close the UTC day at the next midnight. The check never repairs or
    shifts the label - it only answers whether today's bar is still forming.
    """
    sessions = _MARKET_SESSIONS.get(str(market or ""))
    if sessions:
        close_time = sessions[-1][1]
        tzinfo = local_dt.tzinfo or timezone.utc
        close_dt = datetime.combine(local_dt.date(), close_time, tzinfo=tzinfo)
        return now_utc >= close_dt.astimezone(timezone.utc)
    day_end = datetime.combine(local_dt.date() + timedelta(days=1), time(0, 0), tzinfo=timezone.utc)
    return now_utc >= day_end


def _session_total_minutes(market: str) -> Optional[int]:
    """Total regular-session trading minutes for an equity market (lunch excluded)."""
    sessions = _MARKET_SESSIONS.get(str(market))
    if not sessions:
        return None
    total = 0
    for open_time, close_time in sessions:
        total += (close_time.hour * 60 + close_time.minute) - (open_time.hour * 60 + open_time.minute)
    return total


def _hourly_timestamp_is_end_labeled(
    bars: List[Dict[str, Any]],
    tz: ZoneInfo,
    market: str,
) -> bool:
    """Detect feeds that label an hourly candle by its closing clock time.

    Tencent-style A-share feeds commonly return ``1030/1130/1400/1500`` for
    the four hourly bars of a trading day.  Other feeds use the bar-start
    convention, e.g. ``0930/1030/1300/1400``.  We only switch to the closing
    convention when the close markers outnumber the open markers; this avoids
    changing the common start-labeled fixtures while supporting both.
    """
    sessions = _MARKET_SESSIONS.get(market)
    if not sessions:
        return False
    open_hits = 0
    close_hits = 0
    for bar in bars:
        local_dt = _bar_datetime(bar, "60m", tz)[0]
        if local_dt is None:
            continue
        clock = local_dt.time().replace(microsecond=0)
        for open_time, close_time in sessions:
            if clock == open_time:
                open_hits += 1
            if clock == close_time:
                close_hits += 1
    return close_hits > open_hits


def _normalise_end_labeled_hourly_bars(
    bars: List[Dict[str, Any]],
    tz: ZoneInfo,
    market: str,
) -> List[Dict[str, Any]]:
    """Return copies whose timestamp means the start of the hourly candle."""
    if not _hourly_timestamp_is_end_labeled(bars, tz, market):
        return bars
    out: List[Dict[str, Any]] = []
    for bar in bars:
        local_dt, _ = _bar_datetime(bar, "60m", tz)
        if local_dt is None:
            out.append(bar)
            continue
        start_local = local_dt - timedelta(hours=1)
        adjusted = dict(bar)
        raw_time = adjusted.get("time")
        if raw_time is not None and not isinstance(raw_time, bool):
            try:
                if _number(raw_time) is not None:
                    adjusted["time"] = int(start_local.timestamp())
            except (TypeError, ValueError, OverflowError):
                pass
        if "time" not in adjusted or adjusted.get("time") == raw_time:
            for key in ("datetime", "label", "date"):
                value = adjusted.get(key)
                if isinstance(value, str) and _parse_local_datetime(value, tz)[1]:
                    adjusted[key] = start_local.strftime("%Y-%m-%d %H:%M")
                    break
        out.append(adjusted)
    return out


def _aggregate_group(
    group: List[Dict[str, Any]],
    tz_name: str,
    now_utc: datetime,
    require_closed: bool,
    *,
    last_bar_minutes: int = 60,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    tz = ZoneInfo(tz_name)
    first_dt = _bar_datetime(group[0], "60m", tz)[0]
    last_dt = _bar_datetime(group[-1], "60m", tz)[0]
    if first_dt is None or last_dt is None:
        return None, "INVALID_GROUP_TIMESTAMP"
    span_minutes = max(1, min(60, int(last_bar_minutes or 60)))
    last_end = last_dt.astimezone(timezone.utc) + timedelta(minutes=span_minutes)
    explicitly_closed = all(bar.get("closed") is not False for bar in group)
    is_closed = explicitly_closed and last_end <= now_utc.astimezone(timezone.utc)
    if require_closed and not is_closed:
        return None, "BAR_NOT_CLOSED"

    open_value = float(group[0]["open"])
    high_value = max(float(bar["high"]) for bar in group)
    low_value = min(float(bar["low"]) for bar in group)
    close_value = float(group[-1]["close"])
    volume_value = sum(float(bar.get("volume", 0.0) or 0.0) for bar in group)
    if (
        not all(math.isfinite(value) for value in (open_value, high_value, low_value, close_value, volume_value))
        or min(open_value, high_value, low_value, close_value) <= 0
        or volume_value < 0
        or high_value < max(open_value, close_value)
        or low_value > min(open_value, close_value)
    ):
        return None, "AGGREGATE_OHLCV_INVALID"

    start_utc = first_dt.astimezone(timezone.utc)
    label = first_dt.strftime("%Y-%m-%d %H:%M")
    return {
        "time": int(start_utc.timestamp()),
        "label": label,
        "date": label,
        "open": open_value,
        "high": high_value,
        "low": low_value,
        "close": close_value,
        "volume": volume_value,
        "closed": bool(is_closed),
        "is_closed": bool(is_closed),
        "bars_count": 4,
        "aggregation": "60m_to_4h",
    }, None


#: A 4h series shorter than this cannot support rating or backtesting. One or two tiny
#: buckets (for example lunch-break markets where the 240-minute boundary cannot align with
#: hourly source bars) must be reported as unavailable rather than served as history.
MIN_USABLE_4H_BARS = 20


def has_usable_4h_history(result: "AggregationResult") -> bool:
    return bool(result.bars) and len(result.bars) >= MIN_USABLE_4H_BARS


def four_hour_unavailable_reason(result: "AggregationResult") -> str:
    produced = len(result.bars or [])
    return (
        f"该市场只产生 {produced} 根可对齐的 4h 桶（午休等交易时段结构导致 240 分钟边界无法与小时线对齐），"
        f"少于可用的 {MIN_USABLE_4H_BARS} 根。按不可用处理，不以少量 K 线充数。"
    )


def aggregate_60m_bars_to_4h_result(
    bars_60m: List[Dict[str, Any]],
    tz_name: str,
    *,
    market: Optional[str] = None,
    now_utc: Optional[datetime] = None,
    require_closed: bool = True,
) -> AggregationResult:
    """Aggregate genuine 60m bars into complete 4h buckets.

    Equity sessions are grouped by local calendar day from 09:30.  A group must
    contain four hourly bars; one lunch gap of at most two hours is allowed.
    Crypto uses fixed four-hour UTC buckets.  Incomplete or malformed buckets
    are never emitted as partial 4h bars.
    """
    clock = now_utc or datetime.now(timezone.utc)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    validation = validate_bar_series(
        bars_60m,
        interval="60m",
        market=market,
        timezone_name=tz_name,
        now_utc=clock,
        require_closed=False,
    )
    result = AggregationResult(
        rejections=list(validation.rejections),
        input_count=validation.total_bars,
    )
    if not validation.valid_bars:
        result.status = "UNSUPPORTED"
        result.error_code = "UNSUPPORTED_4H_AGGREGATION"
        result.error_message = "No valid 60m bars were available; daily bars are never resampled into 4h."
        return result

    tz = ZoneInfo(str(tz_name or "UTC"))
    aggregation_bars = _normalise_end_labeled_hourly_bars(
        validation.valid_bars,
        tz,
        str(market),
    )
    groups: List[Tuple[List[Dict[str, Any]], Dict[str, Any]]] = []
    if market == "crypto":
        by_bucket: Dict[int, List[Dict[str, Any]]] = {}
        for bar in aggregation_bars:
            local_dt = _bar_datetime(bar, "60m", tz)[0]
            if local_dt is None:
                continue
            epoch = int(local_dt.astimezone(timezone.utc).timestamp())
            bucket = (epoch // 14400) * 14400
            by_bucket.setdefault(bucket, []).append(bar)
        for bucket in sorted(by_bucket):
            group = sorted(
                by_bucket[bucket],
                key=lambda item: int(_bar_datetime(item, "60m", tz)[0].timestamp()),  # type: ignore[union-attr]
            )
            expected = {bucket + (index * 3600) for index in range(4)}
            actual = {
                int(_bar_datetime(item, "60m", tz)[0].astimezone(timezone.utc).timestamp())  # type: ignore[union-attr]
                for item in group
            }
            if actual >= expected:
                bucket_bars = [
                    item
                    for item in group
                    if int(_bar_datetime(item, "60m", tz)[0].timestamp()) in expected  # type: ignore[union-attr]
                ]
                groups.append(
                    (
                        bucket_bars,
                        {
                            "session_date": datetime.fromtimestamp(bucket, tz=timezone.utc).strftime("%Y-%m-%d"),
                            "bucket_start_utc": datetime.fromtimestamp(bucket, tz=timezone.utc).isoformat(),
                            "bucket_minutes": 240,
                        },
                    )
                )
            else:
                result.skipped.append(
                    {
                        "code": "INCOMPLETE_4H_GROUP",
                        "bucket_utc": datetime.fromtimestamp(bucket, tz=timezone.utc).isoformat(),
                        "bar_count": len(actual),
                    }
                )
    elif market in _EQUITY_MARKETS:
        # Session-aligned aggregation.  A 4h bucket is derived from the trading-minute
        # offset from the session open (lunch excluded), never from a wall-clock
        # floor(), and the final bucket is clipped at the session close so the
        # afternoon of a 6.5h US session is not silently dropped.
        session_total = _session_total_minutes(str(market))
        if session_total is None:
            result.status = 'UNSUPPORTED'
            result.error_code = 'UNSUPPORTED_MARKET_4H_POLICY'
            result.error_message = f'No reviewed session map for equity market {market!r}.'
            return result
        by_day: Dict[str, List[Tuple[int, int, Dict[str, Any]]]] = {}
        for bar in aggregation_bars:
            local_dt = _bar_datetime(bar, '60m', tz)[0]
            if local_dt is None:
                continue
            if bar.get('closed') is False or bar.get('is_closed') is False:
                result.skipped.append({'code': 'BAR_NOT_CLOSED', 'timestamp': local_dt.isoformat()})
                continue
            slot, remaining = _session_position(local_dt, str(market))
            if slot is None or remaining is None or remaining <= 0:
                result.skipped.append({'code': 'OUTSIDE_REGULAR_SESSION', 'timestamp': local_dt.isoformat()})
                continue
            # A 60m source bar is clipped at the session close (US 15:30 -> 30m,
            # HK 11:30 -> 30m).  Width is exactly what the session contains.
            width = min(60, remaining)
            by_day.setdefault(local_dt.date().isoformat(), []).append((slot, slot + width, bar))

        for day_key, entries in sorted(by_day.items()):
            entries.sort(key=lambda item: item[0])
            bar_ends = {end for _start, end, _bar in entries}
            coverage_end = 0
            interior_gap = False
            for start, end, _bar in entries:
                if start > coverage_end:
                    result.skipped.append(
                        {
                            'code': 'MISSING_TRADING_MINUTES',
                            'date': day_key,
                            'from_trading_minute': coverage_end,
                            'to_trading_minute': start,
                        }
                    )
                    interior_gap = True
                    break
                coverage_end = max(coverage_end, end)
            if interior_gap:
                result.skipped.append({'code': 'INCOMPLETE_SESSION_COVERAGE', 'date': day_key})
                continue
            if coverage_end <= 0:
                continue

            bucket_start = 0
            alignment_ok = True
            while bucket_start < coverage_end:
                bucket_end = min(bucket_start + 240, coverage_end)
                if bucket_end not in bar_ends:
                    # Splitting a 60m bar to force a 240-minute boundary would
                    # fabricate the OHLC of a bar that the source never printed.
                    result.skipped.append(
                        {
                            'code': 'UNSUPPORTED_4H_SESSION_ALIGNMENT',
                            'date': day_key,
                            'bucket_start_minute': bucket_start,
                            'bucket_end_minute': bucket_end,
                        }
                    )
                    alignment_ok = False
                    break
                bucket_entries = [
                    (start, end, bar)
                    for start, end, bar in entries
                    if start >= bucket_start and end <= bucket_end
                ]
                group_bars = [bar for _start, _end, bar in bucket_entries]
                if not group_bars:
                    alignment_ok = False
                    break
                overlap = False
                previous_end = bucket_start
                for start, end, _bar in sorted(bucket_entries, key=lambda item: item[0]):
                    if start < previous_end:
                        overlap = True
                        break
                    previous_end = end
                if overlap or previous_end != bucket_end:
                    # The feed printed two bars covering the same trading minutes (for
                    # example a session-close print on top of the last hourly bar).
                    # Emitting an aggregate for it would double count volume.
                    result.skipped.append(
                        {
                            "code": "OVERLAPPING_60M_BAR",
                            "date": day_key,
                            "bucket_start_minute": bucket_start,
                            "bucket_end_minute": bucket_end,
                        }
                    )
                    bucket_start = bucket_end
                    continue
                bucket_minutes = bucket_end - bucket_start
                last_start, last_end, _last_bar = max(
                    (item for item in entries if item[0] >= bucket_start and item[1] <= bucket_end),
                    key=lambda item: item[0],
                )
                groups.append(
                    (
                        group_bars,
                        {
                            'session_date': day_key,
                            'bucket_start_minute': bucket_start,
                            'bucket_minutes': bucket_minutes,
                            'is_partial_bucket': bucket_minutes < 240,
                            'session_clipped': (
                                bucket_end >= coverage_end
                                and coverage_end >= session_total
                                and bucket_minutes < 240
                            ),
                            'coverage_incomplete': coverage_end < session_total,
                            'session_minutes_covered': coverage_end,
                            'session_minutes_expected': session_total,
                            'last_bar_minutes': last_end - last_start,
                        },
                    )
                )
                bucket_start = bucket_end
            if not alignment_ok:
                result.skipped.append({'code': 'INCOMPLETE_SESSION_COVERAGE', 'date': day_key})
    elif market is None:
        # Compatibility for internal callers that only know a timezone.  This
        # is a genuine four-hour time bucket, never a daily-to-4h resample.
        by_bucket: Dict[int, Dict[int, Dict[str, Any]]] = {}
        for bar in aggregation_bars:
            local_dt = _bar_datetime(bar, "60m", tz)[0]
            if local_dt is None:
                continue
            epoch = int(local_dt.astimezone(timezone.utc).timestamp())
            bucket = (epoch // 14400) * 14400
            slot = epoch - bucket
            by_bucket.setdefault(bucket, {})[slot] = bar
        for bucket in sorted(by_bucket):
            slots = by_bucket[bucket]
            expected = {index * 3600 for index in range(4)}
            if set(slots) == expected:
                groups.append(
                    (
                        [slots[index] for index in range(4)],
                        {
                            "session_date": datetime.fromtimestamp(bucket, tz=timezone.utc).strftime("%Y-%m-%d"),
                            "bucket_start_utc": datetime.fromtimestamp(bucket, tz=timezone.utc).isoformat(),
                            "bucket_minutes": 240,
                        },
                    )
                )
            else:
                result.skipped.append(
                    {
                        "code": "INCOMPLETE_4H_GROUP",
                        "bucket_utc": datetime.fromtimestamp(bucket, tz=timezone.utc).isoformat(),
                        "bar_count": len(slots),
                    }
                )
    else:
        result.status = "UNSUPPORTED"
        result.error_code = "UNSUPPORTED_MARKET_4H_POLICY"
        result.error_message = f"No reviewed 4h aggregation policy exists for market {market!r}."
        result.skipped.append(
            {
                "code": "UNSUPPORTED_MARKET_4H_POLICY",
                "market": market,
            }
        )
        return result

    output: List[Dict[str, Any]] = []
    session_clipped_count = 0
    incomplete_bucket_count = 0
    coverage_incomplete_count = 0
    for group, bucket_meta in groups:
        aggregate, reason = _aggregate_group(
            group,
            tz_name,
            clock,
            require_closed,
            last_bar_minutes=int((bucket_meta or {}).get("last_bar_minutes") or 60),
        )
        if aggregate is None:
            result.skipped.append(
                {
                    "code": reason or "INVALID_4H_GROUP",
                    "first_bar": str(group[0].get("date") or group[0].get("label") or ""),
                }
            )
            continue
        if bucket_meta:
            for meta_key, meta_value in bucket_meta.items():
                if meta_value is not None:
                    aggregate[meta_key] = meta_value
        aggregate["bars_count"] = len(group)
        aggregate["bar_minutes"] = int((bucket_meta or {}).get("bucket_minutes") or 240)
        output.append(aggregate)
        if aggregate.get("coverage_incomplete"):
            # 当天只覆盖了部分交易时段（例如美股下午整段缺失）：即使已有桶本身是
            # 完整的，系列也不能报 OK。
            coverage_incomplete_count += 1
        if aggregate.get("is_partial_bucket"):
            if aggregate.get("session_clipped"):
                # 交易所当天就这么多交易分钟：这是完整会话的最后一根，不是缺失数据。
                session_clipped_count += 1
            else:
                incomplete_bucket_count += 1

    output.sort(key=lambda item: int(item["time"]))
    result.bars = output
    if not output:
        result.status = "UNSUPPORTED"
        result.error_code = "UNSUPPORTED_4H_AGGREGATION"
        result.error_message = (
            "Unable to form complete, closed 4h bars from 60m input; "
            "the gateway will report UNSUPPORTED instead of using daily bars."
        )
    else:
        # 状态语义：OK = 每个桶都覆盖了它应覆盖的全部交易分钟（含被收盘截断的尾段桶）；
        # PARTIAL = 有交易分钟没被覆盖/数据缺口；UNSUPPORTED = 造不出任何完整桶。
        # 之前把"尾段被收盘截断"也当成 PARTIAL，导致美股 4h 序列永远显示部分可用。
        benign_skips = {"OUTSIDE_REGULAR_SESSION", "BAR_NOT_CLOSED", "OFF_HOURLY_GRID"}
        degraded_skips = [
            item for item in result.skipped if str(item.get("code") or "") not in benign_skips
        ]
        if validation.rejections or incomplete_bucket_count or coverage_incomplete_count or degraded_skips:
            result.status = "PARTIAL"
        else:
            result.status = "OK"
        if session_clipped_count:
            result.notes.append(
                f"{session_clipped_count} 根尾段桶因交易所收盘提前结束而短于 240 分钟；"
                "它们是完整会话的最后一根（session_clipped/is_partial_bucket/bar_minutes 已标注），不是缺失数据。"
            )
        if incomplete_bucket_count:
            result.notes.append(
                f"{incomplete_bucket_count} 根桶未覆盖应覆盖的交易分钟（覆盖不完整），已标为 PARTIAL。"
            )
        if coverage_incomplete_count:
            result.notes.append(
                f"{coverage_incomplete_count} 个交易日只覆盖了部分交易时段（coverage_incomplete），已标为 PARTIAL。"
            )
    return result


def aggregate_60m_bars_to_4h(
    bars_60m: List[Dict[str, Any]],
    tz_name: str,
    *,
    market: Optional[str] = None,
    now_utc: Optional[datetime] = None,
    require_closed: bool = True,
) -> List[Dict[str, Any]]:
    """Compatibility wrapper that returns bars or raises an explicit error."""
    result = aggregate_60m_bars_to_4h_result(
        bars_60m,
        tz_name,
        market=market,
        now_utc=now_utc,
        require_closed=require_closed,
    )
    if not result.bars:
        raise UnsupportedAggregationError(
            result.error_code or "UNSUPPORTED_4H_AGGREGATION",
            result.error_message or "Unable to aggregate 60m bars into 4h bars",
            result,
        )
    return result.bars
