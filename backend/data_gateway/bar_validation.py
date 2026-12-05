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
_VOLUME_METADATA_KEYS = (
    "volume_unit",
    "volume_unit_raw",
    "volume_multiplier",
    "volume_semantics",
)
_VOLUME_UNIT_CONVERSIONS = {
    ("share", "share"): 1.0,
    ("lot", "share"): 100.0,
    ("base_unit", "base_unit"): 1.0,
}
_VOLUME_UNIT_SEMANTICS = {
    ("share", "share"): "traded_shares",
    ("lot", "share"): "traded_shares",
    ("base_unit", "base_unit"): "base_asset_quantity",
}
_BAR_TIME_CONTRACT_KEYS = (
    "bar_start_utc",
    "bar_end_utc",
    "available_at_utc",
)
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


def _explicitly_open(bar: Dict[str, Any]) -> bool:
    """Return true only when a provider clearly marks a bar as not closed."""
    return bar.get("closed") is False or bar.get("is_closed") is False


def _parse_explicit_utc(raw: Any) -> Optional[datetime]:
    """Parse an explicit timezone-aware timestamp without assuming a timezone."""
    if isinstance(raw, datetime):
        parsed = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _explicit_time_contract(
    bar: Dict[str, Any],
) -> Tuple[Optional[Tuple[datetime, datetime, datetime]], Optional[Tuple[str, str]]]:
    """Return all three explicit UTC bounds or a structured contract rejection.

    Explicit bounds are accepted as an indivisible contract.  The loader never
    fills one missing field from another or repairs an inconsistent interval.
    """
    present = [key in bar and bar.get(key) not in (None, "") for key in _BAR_TIME_CONTRACT_KEYS]
    if not any(present):
        return None, None
    if not all(present):
        return None, (
            "BAR_TIME_CONTRACT_INCOMPLETE",
            "bar_start_utc, bar_end_utc and available_at_utc must be supplied together",
        )

    start = _parse_explicit_utc(bar.get("bar_start_utc"))
    end = _parse_explicit_utc(bar.get("bar_end_utc"))
    available = _parse_explicit_utc(bar.get("available_at_utc"))
    if start is None or end is None or available is None:
        return None, (
            "BAR_TIME_CONTRACT_INVALID",
            "explicit bar time fields must be timezone-aware ISO timestamps",
        )
    if end <= start:
        return None, (
            "BAR_END_INVALID",
            "bar_end_utc must be later than bar_start_utc",
        )
    if available < end:
        return None, (
            "AVAILABLE_BEFORE_END",
            "available_at_utc must not precede bar_end_utc",
        )
    return (start, end, available), None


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
        explicit_contract, contract_error = _explicit_time_contract(raw_bar)
        if contract_error is not None:
            result.rejections.append(
                _rejection(index, contract_error[0], contract_error[1], local_dt)
            )
            continue
        if explicit_contract is not None:
            start_matches = (
                explicit_contract[0] == utc_dt
                if intraday
                else explicit_contract[0].astimezone(tz).date() == local_dt.date()
            )
            if not start_matches:
                result.rejections.append(
                    _rejection(
                        index,
                        "BAR_START_MISMATCH",
                        "bar_start_utc must match the bar timestamp",
                        local_dt,
                    )
                )
                continue
        if utc_dt.timestamp() > now_utc_value.timestamp() + float(max_future_skew_seconds):
            result.rejections.append(
                _rejection(index, "FUTURE_BAR", "bar starts after the evaluation clock", local_dt)
            )
            continue
        if intraday and span is not None:
            explicit_end = explicit_contract[1] if explicit_contract is not None else None
            bar_end = explicit_end or (utc_dt + timedelta(seconds=span))
            if require_closed and bar_end.timestamp() > now_utc_value.timestamp() + float(max_future_skew_seconds):
                result.rejections.append(
                    _rejection(index, "BAR_NOT_CLOSED", "bar end is after the evaluation clock", local_dt)
                )
                continue
            if (
                require_closed
                and explicit_contract is not None
                and explicit_contract[2].timestamp()
                > now_utc_value.timestamp() + float(max_future_skew_seconds)
            ):
                result.rejections.append(
                    _rejection(
                        index,
                        "BAR_NOT_AVAILABLE",
                        "bar is not available at the evaluation clock",
                        local_dt,
                    )
                )
                continue
            if require_closed and _explicitly_open(raw_bar):
                result.rejections.append(
                    _rejection(index, "BAR_NOT_CLOSED", "source marked the bar as open", local_dt)
                )
                continue
        elif intraday and require_closed and _explicitly_open(raw_bar):
            result.rejections.append(
                _rejection(index, "BAR_NOT_CLOSED", "source marked the bar as open", local_dt)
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
    return close_hits > 0 and close_hits >= open_hits


def normalize_hourly_bar_timestamp_semantics(
    bars: List[Dict[str, Any]],
    tz: ZoneInfo,
    market: str,
) -> List[Dict[str, Any]]:
    """Return copies whose timestamp means the start of the hourly candle.

    End-labelled feeds are made explicit by attaching start, true close and
    availability bounds.  A bar that already carries any part of the explicit
    contract is left untouched so malformed contracts are rejected rather than
    silently repaired.
    """
    if any(
        key in bar and bar.get(key) not in (None, "")
        for bar in bars
        for key in _BAR_TIME_CONTRACT_KEYS
    ):
        return bars
    if not _hourly_timestamp_is_end_labeled(bars, tz, market):
        return bars
    out: List[Dict[str, Any]] = []
    previous_local: Optional[datetime] = None
    for bar in bars:
        local_dt, _ = _bar_datetime(bar, "60m", tz)
        if local_dt is None:
            out.append(bar)
            continue
        start_local = local_dt - timedelta(hours=1)
        if previous_local is not None:
            gap_seconds = (local_dt - previous_local).total_seconds()
            if 0 < gap_seconds < 3600:
                # A 6.5-hour equity session produces a final 30-minute bar.
                # Its close label is also the start of the last partial slot.
                start_local = previous_local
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
        start_utc = start_local.astimezone(timezone.utc)
        end_utc = local_dt.astimezone(timezone.utc)
        adjusted["bar_start_utc"] = start_utc.isoformat().replace("+00:00", "Z")
        adjusted["bar_end_utc"] = end_utc.isoformat().replace("+00:00", "Z")
        adjusted["available_at_utc"] = end_utc.isoformat().replace("+00:00", "Z")
        out.append(adjusted)
        previous_local = local_dt
    return out


def _normalise_end_labeled_hourly_bars(
    bars: List[Dict[str, Any]],
    tz: ZoneInfo,
    market: str,
) -> List[Dict[str, Any]]:
    """Backward-compatible private alias for end-label normalisation."""
    return normalize_hourly_bar_timestamp_semantics(bars, tz, market)


def _volume_metadata_rejection_reason(group: List[Dict[str, Any]]) -> Optional[str]:
    required_metadata = (
        "volume_unit",
        "volume_unit_raw",
        "volume_multiplier",
        "volume_semantics",
    )
    metadata_presence = {
        key: [
            key in bar
            and bar.get(key) is not None
            and str(bar.get(key)).strip() != ""
            for bar in group
        ]
        for key in required_metadata
    }
    metadata_present = any(
        any(present) for present in metadata_presence.values()
    )
    if group and not metadata_present:
        return "VOLUME_UNIT_METADATA_MISSING"
    if any(
        not present_flags
        or (any(present_flags) and not all(present_flags))
        for present_flags in metadata_presence.values()
    ):
        return "VOLUME_UNIT_MISMATCH"

    for key in _VOLUME_METADATA_KEYS:
        present = [
            key in bar and bar.get(key) is not None and str(bar.get(key)).strip() != ""
            for bar in group
        ]
        if any(present) and not all(present):
            return "VOLUME_UNIT_MISMATCH"
        if not all(present):
            continue

        if key == "volume_multiplier":
            numeric_values: List[float] = []
            for bar in group:
                try:
                    value = float(bar[key])
                except (TypeError, ValueError, OverflowError):
                    return "VOLUME_UNIT_MISMATCH"
                if not math.isfinite(value) or value <= 0:
                    return "VOLUME_UNIT_MISMATCH"
                numeric_values.append(value)
            if max(numeric_values) - min(numeric_values) > max(1e-12, max(numeric_values) * 1e-9):
                return "VOLUME_UNIT_MISMATCH"
        else:
            text_values = {str(bar[key]).strip().lower() for bar in group}
            if len(text_values) != 1:
                return "VOLUME_UNIT_MISMATCH"

    raw_present = ["raw_volume" in bar and bar.get("raw_volume") is not None for bar in group]
    if any(raw_present) and not all(raw_present):
        return "VOLUME_UNIT_MISMATCH"
    if metadata_present and not all(raw_present):
        return "VOLUME_UNIT_MISMATCH"

    if all(raw_present):
        raw_values: List[float] = []
        for bar in group:
            try:
                value = float(bar["raw_volume"])
            except (TypeError, ValueError, OverflowError):
                return "VOLUME_UNIT_MISMATCH"
            if not math.isfinite(value) or value < 0:
                return "VOLUME_UNIT_MISMATCH"
            raw_values.append(value)

        multiplier: Optional[float] = None
        if "volume_multiplier" in group[0]:
            try:
                multiplier = float(group[0]["volume_multiplier"])
            except (TypeError, ValueError, OverflowError):
                return "VOLUME_UNIT_MISMATCH"
            if not math.isfinite(multiplier) or multiplier <= 0:
                return "VOLUME_UNIT_MISMATCH"

        ratios: List[float] = []
        for bar, raw_value in zip(group, raw_values):
            try:
                normalized = float(bar.get("volume", 0.0) or 0.0)
            except (TypeError, ValueError, OverflowError):
                return "VOLUME_UNIT_MISMATCH"
            if not math.isfinite(normalized) or normalized < 0:
                return "VOLUME_UNIT_MISMATCH"
            if multiplier is not None and not math.isclose(
                normalized,
                raw_value * multiplier,
                rel_tol=1e-9,
                abs_tol=1e-6,
            ):
                return "VOLUME_UNIT_MISMATCH"
            if raw_value > 0:
                ratio = normalized / raw_value
                if not math.isfinite(ratio) or ratio <= 0:
                    return "VOLUME_UNIT_MISMATCH"
                ratios.append(ratio)
        if ratios and max(ratios) - min(ratios) > max(1e-12, max(ratios) * 1e-6):
            return "VOLUME_UNIT_MISMATCH"

        raw_unit = str(group[0].get("volume_unit_raw") or "").strip().lower()
        normalized_unit = (
            str(group[0].get("volume_unit") or "").strip().lower()
        )
        semantics = (
            str(group[0].get("volume_semantics") or "").strip().lower()
        )
        expected_multiplier = _VOLUME_UNIT_CONVERSIONS.get(
            (raw_unit, normalized_unit)
        )
        expected_semantics = _VOLUME_UNIT_SEMANTICS.get(
            (raw_unit, normalized_unit)
        )
        if (
            expected_multiplier is None
            or multiplier is None
            or not math.isclose(
                multiplier,
                expected_multiplier,
                rel_tol=0.0,
                abs_tol=1e-9,
            )
            or semantics != expected_semantics
        ):
            return "VOLUME_UNIT_MISMATCH"

    return None


def _aggregate_group(
    group: List[Dict[str, Any]],
    tz_name: str,
    now_utc: datetime,
    require_closed: bool,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    tz = ZoneInfo(tz_name)
    first_dt = _bar_datetime(group[0], "60m", tz)[0]
    last_dt = _bar_datetime(group[-1], "60m", tz)[0]
    if first_dt is None or last_dt is None:
        return None, "INVALID_GROUP_TIMESTAMP"
    last_span_minutes = int(
        group[-1].get("_aggregation_remaining_minutes", 60)
    )
    if last_span_minutes <= 0 or last_span_minutes > 60:
        return None, "INVALID_GROUP_TIMESTAMP"
    last_contract, _ = _explicit_time_contract(group[-1])
    last_end = (
        last_contract[1]
        if last_contract is not None
        else last_dt.astimezone(timezone.utc) + timedelta(minutes=last_span_minutes)
    )
    explicitly_closed = all(not _explicitly_open(bar) for bar in group)
    clock = now_utc.astimezone(timezone.utc)
    available_at = last_end
    for bar in group:
        contract, _ = _explicit_time_contract(bar)
        if contract is not None:
            available_at = max(available_at, contract[2])
    is_closed = explicitly_closed and last_end <= clock and available_at <= clock
    if require_closed:
        if not explicitly_closed or last_end > clock:
            return None, "BAR_NOT_CLOSED"
        if available_at > clock:
            return None, "BAR_NOT_AVAILABLE"

    volume_rejection = _volume_metadata_rejection_reason(group)
    if volume_rejection is not None:
        return None, volume_rejection

    open_value = float(group[0]["open"])
    high_value = max(float(bar["high"]) for bar in group)
    low_value = min(float(bar["low"]) for bar in group)
    close_value = float(group[-1]["close"])
    volume_value = sum(float(bar.get("volume", 0.0) or 0.0) for bar in group)
    has_raw_volume = all("raw_volume" in bar and bar.get("raw_volume") is not None for bar in group)
    raw_volume_value = (
        sum(float(bar.get("raw_volume", 0.0) or 0.0) for bar in group)
        if has_raw_volume
        else None
    )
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
    aggregate = {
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
        "bars_count": len(group),
        "source_span_minutes": sum(
            min(
                60,
                int(bar.get("_aggregation_remaining_minutes", 60)),
            )
            for bar in group
        ),
        "partial_source_bars": sum(
            1
            for bar in group
            if int(bar.get("_aggregation_remaining_minutes", 60)) < 60
        ),
        "aggregation": "60m_to_4h",
        "bar_start_utc": start_utc.isoformat().replace("+00:00", "Z"),
        "bar_end_utc": last_end.isoformat().replace("+00:00", "Z"),
        "available_at_utc": available_at.isoformat().replace("+00:00", "Z"),
    }
    if raw_volume_value is not None:
        aggregate["raw_volume"] = raw_volume_value
    for key in (
        "volume_unit",
        "volume_unit_raw",
        "volume_multiplier",
        "volume_semantics",
    ):
        if key in group[0]:
            aggregate[key] = group[0][key]
    return aggregate, None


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
    tz = ZoneInfo(str(tz_name or "UTC"))
    prepared_bars = normalize_hourly_bar_timestamp_semantics(
        list(bars_60m),
        tz,
        str(market),
    )
    validation = validate_bar_series(
        prepared_bars,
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
    if validation.valid_bars and any(
        rejection.code == "MISSING_BAR_TIME"
        for rejection in validation.rejections
    ):
        result.status = "UNSUPPORTED"
        result.error_code = "MIXED_DAILY_AND_INTRADAY_BARS"
        result.error_message = (
            "Daily/weekly rows were mixed with 60m rows. The mixed series is "
            "rejected instead of silently emitting partial 4h bars."
        )
        return result
    if not validation.valid_bars:
        result.status = "UNSUPPORTED"
        result.error_code = "UNSUPPORTED_4H_AGGREGATION"
        result.error_message = "No valid 60m bars were available; daily bars are never resampled into 4h."
        return result

    aggregation_bars = validation.valid_bars
    groups: List[List[Dict[str, Any]]] = []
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
                groups.append([item for item in group if int(_bar_datetime(item, "60m", tz)[0].timestamp()) in expected])  # type: ignore[union-attr]
            else:
                result.skipped.append(
                    {
                        "code": "INCOMPLETE_4H_GROUP",
                        "bucket_utc": datetime.fromtimestamp(bucket, tz=timezone.utc).isoformat(),
                        "bar_count": len(actual),
                    }
                )
    elif market in _EQUITY_MARKETS:
        by_day_and_bucket: Dict[Tuple[str, int], List[Tuple[int, Dict[str, Any]]]] = {}
        session_minutes = sum(
            int((close_time.hour * 60 + close_time.minute) - (open_time.hour * 60 + open_time.minute))
            for open_time, close_time in _MARKET_SESSIONS[str(market)]
        )
        for bar in aggregation_bars:
            local_dt = _bar_datetime(bar, "60m", tz)[0]
            if local_dt is None:
                continue
            slot, remaining = _session_position(local_dt, str(market))
            if slot is None or remaining is None:
                result.skipped.append(
                    {
                        "code": "OUTSIDE_REGULAR_SESSION",
                        "timestamp": local_dt.isoformat(),
                    }
                )
                continue
            if slot % 60:
                result.skipped.append(
                    {
                        "code": "OFF_HOURLY_GRID",
                        "timestamp": local_dt.isoformat(),
                        "trading_minute": slot,
                    }
                )
                continue
            bucket = slot // 240
            key = (local_dt.date().isoformat(), bucket)
            annotated = dict(bar)
            annotated["_aggregation_remaining_minutes"] = min(60, remaining)
            by_day_and_bucket.setdefault(key, []).append((slot, annotated))

        for (day_key, bucket), entries in sorted(by_day_and_bucket.items()):
            bucket_start = bucket * 240
            bucket_end = min(bucket_start + 240, session_minutes)
            expected = set(range(bucket_start, bucket_end, 60))
            actual = {slot for slot, _ in entries}
            if actual == expected:
                groups.append([bar for _, bar in sorted(entries, key=lambda item: item[0])])
            else:
                result.skipped.append(
                    {
                        "code": "INCOMPLETE_4H_GROUP",
                        "date": day_key,
                        "bucket": bucket,
                        "bar_count": len(actual),
                        "missing_slots": sorted(expected - actual),
                    }
                )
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
                groups.append([slots[index] for index in range(4)])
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
    for group in groups:
        aggregate, reason = _aggregate_group(group, tz_name, clock, require_closed)
        if aggregate is None:
            result.skipped.append(
                {
                    "code": reason or "INVALID_4H_GROUP",
                    "first_bar": str(group[0].get("date") or group[0].get("label") or ""),
                }
            )
            continue
        output.append(aggregate)

    output.sort(key=lambda item: int(item["time"]))
    result.bars = output
    if not output:
        result.status = "UNSUPPORTED"
        volume_codes = {
            "VOLUME_UNIT_MISMATCH",
            "VOLUME_UNIT_METADATA_MISSING",
        }
        skipped_codes = {str(item.get("code") or "") for item in result.skipped}
        if skipped_codes and skipped_codes <= volume_codes:
            result.error_code = (
                "VOLUME_UNIT_METADATA_MISSING"
                if "VOLUME_UNIT_METADATA_MISSING" in skipped_codes
                else "VOLUME_UNIT_MISMATCH"
            )
            result.error_message = (
                "The source 60m bars do not prove one complete, consistent volume "
                "unit; the gateway refuses to emit a 4h volume bar without that evidence."
            )
        else:
            result.error_code = "UNSUPPORTED_4H_AGGREGATION"
            result.error_message = (
                "Unable to form complete, closed 4h bars from 60m input; "
                "the gateway will report UNSUPPORTED instead of using daily bars."
            )
    elif validation.rejections or result.skipped:
        result.status = "PARTIAL"
    else:
        result.status = "OK"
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
